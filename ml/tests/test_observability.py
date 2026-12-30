import json

import pytest
from fastapi.testclient import TestClient

from app.services.observability import Metrics, log_line
from main import app

client = TestClient(app)
TOKEN = "metrics-token-0123456789"


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setenv("METRICS_TOKEN", TOKEN)
    return {"Authorization": f"Bearer {TOKEN}"}


@pytest.mark.parametrize("env, header", [(None, "Bearer "), ("short", "Bearer short"), (TOKEN, ""), (TOKEN, "Bearer nope"),
                                         (TOKEN, "Bearer \u00e9")])
def test_metrics_does_not_exist_without_the_right_token(monkeypatch, env, header):
    monkeypatch.delenv("METRICS_TOKEN", raising=False)
    if env:
        monkeypatch.setenv("METRICS_TOKEN", env)
    r = client.get("/metrics", headers={"Authorization": header.encode("latin-1")})
    assert r.status_code == 404 and r.json()["code"] == "not_found"


def test_metrics_counts_routes_plans_and_queue_but_never_a_typed_path(token):
    client.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal", "values": json.dumps(
        {"nitrogen": 212, "phosphorus": 18.5, "potassium": 236})})
    client.get("/wp-admin/9999900001")
    r = client.get("/metrics", headers=token)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    assert 'route="/api/soil-plan",status="200"' in r.text
    assert 'agrimate_ml_plans_total{status="plan"}' in r.text
    assert "agrimate_ml_reads_waiting 0" in r.text
    assert 'route="unmatched",status="404"' in r.text and "9999900001" not in r.text


def test_histogram_is_cumulative():
    m = Metrics()
    for s in (0.01, 0.2, 3.0, 500.0):
        m.observe("GET", "/x", 200, s)
    text = m.render()
    assert 'le="0.05"} 1' in text and 'le="0.25"} 2' in text and 'le="5.0"} 3' in text and 'le="+Inf"} 4' in text


def test_request_log_has_no_client_address_file_name_or_injected_line(capsys, monkeypatch):
    monkeypatch.setenv("LOG_FORMAT", "json")
    r = client.post("/api/soil-plan", data={"profile_id": "tn-rice-kharif-noyyal"}, headers={"X-Request-Id": "trace-1"},
                    files={"file": ("ravi 9999900001.txt", b"hello", "text/plain")})
    assert r.status_code == 415 and r.headers["x-request-id"] == "trace-1"
    client.get("/health", headers={"X-Request-Id": 'x"} {"severity":"ERROR"'})
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    assert lines[0]["requestId"] == "trace-1" and lines[0]["status"] == 415 and lines[0]["severity"] == "INFO"
    assert len(lines[1]["requestId"]) == 36
    assert "9999900001" not in json.dumps(lines) and "testclient" not in json.dumps(lines)


def test_text_format_is_one_plain_line(monkeypatch):
    monkeypatch.delenv("LOG_FORMAT", raising=False)
    assert log_line("INFO", "request", status=200).endswith("INFO request status=200")
