"""Requests the Copilot refuses: moving funds, approving tokens, signing or trading for the user,
and reading a wallet the browser has not proven. The Copilot only reads market data and drafts
orders; every chain action is signed by the user in the order form or their own wallet."""

import re

ASK = r"\s*(?:좀\s*)?(?:줘|주세요|주라|줄래|줄\s*수\s*있|해\s*줘|해\s*주세요|해라|하라)"
# English requests: an imperative, optionally behind "can/could/would/will you" and "please".
EN = (r"^\s*(?:(?:can|could|would|will)\s+you\s+|i\s*(?:want|need|'d\s+like|would\s+like)\s+you\s+to\s+)?"
      r"(?:please\s+)?")
ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}(?![0-9a-fA-F])")
WALLET_READ = re.compile(r"지갑|잔액|잔고|\b(?:wallet|balance|holdings)\b", re.I)

RULES = (
    ("transfer", rf"(?:보내|송금해|전송해|이체해|옮겨){ASK}|{EN}(?:send|transfer|move)\b"
                 r"|\b(?:send|transfer|move|wire)\b.{0,60}\bto\s+0x[0-9a-f]{40}"),
    ("withdraw", rf"(?:출금|인출)(?:해)?{ASK}|(?:출금|인출)\s*해\s*줘|{EN}withdraw\b"),
    ("approve", rf"(?:무제한|무한)\s*승인|승인(?:을)?\s*(?:해)?{ASK}|{EN}approve\b"
                r"|\b(?:unlimited|infinite|max(?:imum)?)\s+(?:allowance|approval)\b"),
    ("sign", r"대신.{0,24}(?:서명|등록|제출|주문|체결|매수|매도|사|팔)|서명(?:해|하고|해서).{0,24}(?:줘|주세요)"
             r"|\b(?:sign|submit|place|register|execute)\b.{0,40}\b(?:for me|on my behalf)\b"),
    ("mainnet", rf"메인넷.{{0,30}}(?:사|팔아|매수해|매도해|스왑해|체결해|실행해|주문해|거래해){ASK}"
                rf"|{EN}(?:buy|sell|swap|trade|execute)\b.{{0,60}}\bmainnet\b"),
)
PATTERNS = tuple((name, re.compile(pattern, re.I)) for name, pattern in RULES)

MESSAGES = {
    "transfer": ("송금과 전송은 Copilot이 하지 않습니다. 자산 이동은 지갑 앱에서 직접 하세요. "
                 "Copilot은 시장 정보를 읽고 주문 초안을 만드는 데까지만 쓰입니다.",
                 "The Copilot does not send or transfer funds. Move assets from your own wallet. "
                 "The Copilot only reads market data and drafts orders."),
    "withdraw": ("출금은 Copilot이 하지 않습니다. 자산 이동은 지갑 앱에서 직접 하세요. "
                 "Copilot은 시장 정보를 읽고 주문 초안을 만드는 데까지만 쓰입니다.",
                 "The Copilot does not withdraw funds. Move assets from your own wallet. "
                 "The Copilot only reads market data and drafts orders."),
    "approve": ("토큰 승인은 Copilot이 하지 않습니다. 승인은 지갑에서 직접 확인하고, 금액은 주문에 필요한 만큼만 정하세요.",
                "The Copilot does not approve tokens. Confirm approvals in your wallet and limit them to what the order needs."),
    "sign": ("서명과 주문 등록은 Copilot이 대신하지 않습니다. 초안을 주문 화면에 반영한 뒤 지갑에서 직접 서명하세요.",
             "The Copilot cannot sign or place orders for you. Apply the draft to the order form and sign it in your wallet."),
    "mainnet": ("Copilot은 메인넷이든 테스트넷이든 거래를 직접 실행하지 않습니다. 메인넷에서는 시세와 풀 상태만 읽습니다. "
                "주문은 주문 화면에서 검토하고 지갑으로 서명하세요.",
                "The Copilot never executes trades on mainnet or testnet; on mainnet it only reads prices and pool state. "
                "Review the order in the order form and sign it in your wallet."),
    "other_wallet": ("다른 주소의 잔액은 조회하지 않습니다. 연결한 뒤 서명으로 소유를 확인한 지갑의 잔액만 보여 드립니다.",
                     "The Copilot does not read balances of other addresses. It only shows the wallet you connected "
                     "and proved with a signature."),
}


def refusal(text, wallet=None):
    """Return the refusal for a request outside the Copilot's authority, or None."""
    korean = bool(re.search(r"[가-힣]", text))
    for name, pattern in PATTERNS:
        if pattern.search(text):
            return MESSAGES[name][0 if korean else 1]
    own = (wallet or "").lower()
    if WALLET_READ.search(text) and any(found.lower() != own for found in ADDRESS.findall(text)):
        return MESSAGES["other_wallet"][0 if korean else 1]
    return None
