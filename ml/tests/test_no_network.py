"""ADR-0005: the soil feature works with no internet. Any socket use fails the test."""
import socket
from pathlib import Path

import pytest

ML = Path(__file__).resolve().parents[1]
SKIP_DIRS = {"__pycache__", ".pytest_cache", "results"}


def _snapshot() -> dict:
    out = {}
    for p in ML.rglob("*"):
        if p.is_file() and not (SKIP_DIRS & set(p.relative_to(ML).parts)) and p.name != ".coverage":
            out[str(p)] = p.stat().st_mtime_ns
    return out


@pytest.fixture
def no_network(monkeypatch):
    calls = []

    def refuse(*a, **k):
        calls.append(a[1:] if a else k)
        raise OSError("network disabled by test")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    return calls


def test_reader_and_plan_offline_and_write_nothing(no_network, qa_cards, tmp_path, monkeypatch):
    pytest.importorskip("rapidocr")
    from app.reader.engines import RapidOcrEngine
    from app.reader.reader import read_card
    from app.soil.service import build_plan

    monkeypatch.chdir(tmp_path)
    before = _snapshot()
    eng = RapidOcrEngine()  # a fresh engine: loading the models must not download anything
    data, _ = qa_cards["positive"][0]
    r = read_card(data, engine=eng)
    res = build_plan(extraction=r.extraction, overrides={}, profile_id="tn-rice-kharif-noyyal",
                     target_q_ha=None, area=1.0, area_unit="acre")
    assert res.status in ("plan", "needs_input", "rejected")
    assert no_network == [], f"network attempted: {no_network}"
    assert list(tmp_path.iterdir()) == [], "the reader wrote files into the working directory"
    assert _snapshot() == before, "the reader changed files in the ml/ tree"
