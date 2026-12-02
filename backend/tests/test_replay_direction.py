"""R3: replay evidence is checked per side for direction (a seller must receive at least the DEX
quote, a buyer must pay at most it); a reversed table is no evidence of savings."""

import json
import shutil
from pathlib import Path

import pytest

from backend.app.api import retail

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = "docs/agents/agent-d/browser-fork.json"
RECORD = "backend/fixtures/retail-replay.json"


def sandbox(tmp_path, monkeypatch, change=None):
    for rel in (EVIDENCE, RECORD):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, tmp_path / rel)
    if change:
        path = tmp_path / EVIDENCE
        data = json.loads(path.read_text())
        change(data)
        path.write_text(json.dumps(data))
    monkeypatch.setattr(retail, "ROOT", tmp_path)


def replay():
    return retail.price_order(retail.Preview(mode="replay", amount="1000"))


def test_replay_numbers_unchanged_for_the_real_evidence(tmp_path, monkeypatch):
    sandbox(tmp_path, monkeypatch)
    result = replay()
    assert result["status"] == "Archived result"
    assert float(result["total"]) == 0.28893984


def test_seller_receiving_less_than_the_dex_quote_is_rejected(tmp_path, monkeypatch):
    def worse(data):
        seller = data["participants"][0]
        seller["received"] = str(int(seller["benchmarkUSDT"]) - 1)

    sandbox(tmp_path, monkeypatch, worse)
    with pytest.raises(ValueError, match="REPLAY_EVIDENCE_MISMATCH"):
        replay()


def test_buyer_paying_more_than_the_dex_quote_is_rejected(tmp_path, monkeypatch):
    def worse(data):
        buyer = data["participants"][1]
        buyer["spent"] = str(int(buyer["benchmarkUSDT"]) + 1)

    sandbox(tmp_path, monkeypatch, worse)
    with pytest.raises(ValueError, match="REPLAY_EVIDENCE_MISMATCH"):
        replay()


def test_sides_swapped_in_the_table_are_rejected(tmp_path, monkeypatch):
    def swapped(data):
        data["participants"].reverse()

    sandbox(tmp_path, monkeypatch, swapped)
    with pytest.raises(ValueError, match="REPLAY_EVIDENCE_MISMATCH"):
        replay()
