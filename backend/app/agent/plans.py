"""Stored local execution proposals. Only the registered owner can approve a specific plan."""
import secrets
import time
from eth_account import Account
from eth_account.messages import encode_defunct
from sqlalchemy import select
from ..models import tables as db
from .orchestrator import plan_hash


def proposal(store, quote_id, profile, contract):
    now = int(time.time())
    with store.write() as conn:
        quote = conn.execute(select(db.quotes).where(db.quotes.c.id==quote_id)).mappings().one()
        selected = quote["comparison"]["selected"]
        if selected is None:
            raise ValueError("NO_ELIGIBLE_PLAN")
        identity = quote["order_id"]
        rows = [store.one(conn, item["orderId"]) for item in selected["savings"]]
        body = dict(orderId=identity, owner=rows[0]["body"]["maker"], network=profile.name,
                    chainId=profile.chain_id, contract=contract, blockHash=quote["comparison"]["blockHash"],
                    candidate=selected, versions={r["digest"]:r["remaining"] for r in rows},
                    created=now, expires=min(now+30, *(int(r["body"]["expiry"]) for r in rows)),
                    nonce=secrets.token_hex(16))
        digest = plan_hash(body)
        pid = conn.execute(db.plans.insert().values(quote_id=quote_id,
                         plan=dict(proposal=body, digest=digest, consumed=False))).inserted_primary_key[0]
        return {"planId":pid, "planHash":digest, "expires":body["expires"], "plan":body}


def approve(worker, pid, signature, profile, contract):
    if worker.mode not in {"MOCK","FORK"}:
        raise ValueError("LOCAL_APPROVAL_REQUIRED")
    now = int(time.time())
    with worker.store.write() as conn:
        saved = conn.scalar(select(db.plans.c.plan).where(db.plans.c.id==pid))
        if not saved or "proposal" not in saved or saved["consumed"]:
            raise ValueError("PLAN_UNAVAILABLE")
        p = saved["proposal"]
        digest = plan_hash(p)
        if digest != saved["digest"] or p["expires"] <= now or p["network"] != profile.name or p["contract"] != contract:
            raise ValueError("PLAN_EXPIRED_OR_CHANGED")
        owner = Account.recover_message(encode_defunct(primitive=bytes.fromhex(digest[2:])),signature=signature)
        if owner != p["owner"]:
            raise ValueError("OWNER_APPROVAL_REQUIRED")
        book = {e.id:e for e in worker.store.active(conn,now)}
        if any(k not in book or str(book[k].remaining)!=str(v) for k,v in p["versions"].items()):
            raise ValueError("ORDER_CHANGED")
        entry = book.pop(p["orderId"])
        if any(book[k].order.allowAutoExecution is False for k in p["versions"] if k!=entry.id):
            raise ValueError("COUNTERPARTY_PERMISSION_REQUIRED")
        worker.evaluate(conn,entry,list(book.values()),worker.market,now,execute=True,approved=p)
        conn.execute(db.plans.update().where(db.plans.c.id==pid).values(plan={**saved,"consumed":True}))
    return {"status":"MOCK_SETTLED" if worker.mode=="MOCK" else "QUEUED_ON_LOCAL_FORK","planHash":digest}
