"""The web scan can fail, and it knows every route of the API."""
import json
import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
DAST = ROOT / "scripts" / "dast"
sys.path.append(str(DAST))
import report  # noqa: E402


def _zap(risk="2", rule="40018", uri="http://localhost:3000/api/listings", param="crop_type"):
    hit = {"uri": uri, "method": "GET", "param": param, "attack": "", "evidence": ""}
    return {"site": [{"@name": "x", "alerts": [{"alertRef": rule, "alert": "A", "riskcode": risk, "instances": [hit]}]}]}


ENTRY = {"rule": "40018", "url": "[^?]*/api/listings", "param": "crop_type", "reason": "why"}


@pytest.mark.parametrize("risk,passes", [("3", False), ("2", False), ("1", False), ("0", True)])
def test_every_alert_above_info_fails_and_is_shown(risk, passes):
    lines, ok = report.judge(_zap(risk), [])
    assert ok is passes
    assert "http://localhost:3000/api/listings" in "\n".join(lines)


@pytest.mark.parametrize("alert,passes", [
    ({}, True),
    ({"rule": "40019"}, False),
    ({"param": "quantity_kg"}, False),
    ({"uri": "http://localhost:3000/api/listings/mine"}, False),
    ({"uri": "http://localhost:3000/x?next=/api/listings"}, False),
])
def test_an_exception_covers_one_rule_on_one_address_and_field(alert, passes):
    lines, ok = report.judge(_zap(**alert), [ENTRY])
    assert ok is passes
    assert any("why" in line for line in lines) is passes


def test_an_exception_without_an_alert_must_go():
    lines, ok = report.judge({"site": []}, [ENTRY])
    assert not ok and "REMOVE" in lines[0]


def test_accepted_entries_have_a_reason():
    for entry in json.loads((DAST / "accepted.json").read_text(encoding="utf-8")):
        assert len(entry["reason"]) > 40 and re.compile(entry["url"])


def _routes_of_the_code() -> set[str]:
    source = ROOT / "backend" / "src"
    app = (source / "app.ts").read_text(encoding="utf-8")
    files = dict(re.findall(r"import \{ (create\w+Router) \} from '\./(\w+)'", app))
    found = {f"{m.upper()} {p}" for m, p in re.findall(r"\bapp\.(get|post|put|patch|delete)\('([^']+)'", app)}
    for prefix, factory in re.findall(r"app\.use\('([^']+)', (create\w+Router)\(", app):
        text = (source / f"{files[factory]}.ts").read_text(encoding="utf-8")
        for method, path in re.findall(r"\brouter\.(get|post|put|patch|delete)\('([^']+)'", text):
            found.add(f"{method.upper()} {prefix}{path if path != '/' else ''}")
    return {re.sub(r":(\w+)", r"{\1}", route) for route in found}


def test_the_scan_knows_every_route_of_the_api():
    described = yaml.safe_load((DAST / "api.yaml").read_text(encoding="utf-8"))
    scanned = {f"{method.upper()} {path}" for path, methods in described["paths"].items() for method in methods}
    left_out = set(described["x-not-scanned"])
    assert not scanned & left_out
    code = _routes_of_the_code()
    assert len(code) > 20                      # the patterns above still find the routes
    assert scanned | left_out == code


def test_the_plan_proves_that_the_scan_worked():
    jobs = yaml.safe_load((DAST / "plan.yaml").read_text(encoding="utf-8"))["jobs"]
    kinds = [job["type"] for job in jobs]
    # answers.js sees every answer from the start. ZAP's own counters (stats.code.*) skip the attack phase.
    assert kinds[0] == "script" and jobs[0]["parameters"]["source"].endswith("/answers.js")
    assert (DAST / "answers.js").exists()
    # A failed test ends the plan, so the report comes first.
    tested = next(n for n, job in enumerate(jobs) if job.get("tests"))
    assert kinds.index("activeScan") < kinds.index("report") < tested < kinds.index("exitStatus")
    tests = jobs[tested]["tests"]
    assert {t["site"] for t in tests} == {"${WEB}", "${API}", "${ML}"}
    assert all(t["statistic"].startswith("dast.code.") and t["value"] >= 50 and t["onFail"] == "error" for t in tests)


def test_a_server_error_fails_and_shows_the_request():
    alert = _zap("1", "100000", "http://localhost:8000/api/soil-report", "status 503")
    alert["site"][0]["alerts"][0]["instances"][0]["attack"] = '{"state":"odd"}'
    accepted = [e for e in json.loads((DAST / "accepted.json").read_text(encoding="utf-8")) if e["rule"] == "100000"]
    lines, ok = report.judge(alert, accepted)      # the accepted 503 is for speech only
    assert not ok and '{"state":"odd"}' in "\n".join(lines)


def test_only_the_https_rule_is_off_and_the_ports_it_is_about_are_closed_to_other_machines():
    """HTTPS is the proxy's job, so the only way in must be that proxy: every port of the real setup is on loopback."""
    jobs = yaml.safe_load((DAST / "plan.yaml").read_text(encoding="utf-8"))["jobs"]
    policy = next(job for job in jobs if job["type"] == "activeScan")["policyDefinition"]
    assert [(rule["id"], rule["threshold"]) for rule in policy["rules"]] == [(10106, "off")] and set(policy) == {"rules"}
    services = yaml.safe_load((ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8"))["services"]
    ports = {name: service.get("ports", []) for name, service in services.items()}
    assert ports.pop("db") == []
    assert all(ports.values()) and all(p.startswith("127.0.0.1:") for each in ports.values() for p in each), ports
    assert not any(service.get("network_mode") for service in services.values())


ZAP_SAID = """Job activeScan set maxScanDurationInMins = 25
Job activeScan started
{}Job activeScan finished, time taken: {}
"""


@pytest.mark.parametrize("cut,took,reason", [
    ("", "00:05:50", ""),
    ("", "00:24:59", ""),
    ("Job activeScan terminated\n", "00:25:05", "ran out of its 25 minutes"),   # the first build on Google, 24 Dec
    ("", "00:25:05", "ran out of its 25 minutes"),                              # if ZAP ever words it differently
    ("", "01:02:00", "ran out of its 25 minutes"),
])
def test_an_attack_that_ran_out_of_time_is_not_a_pass(cut, took, reason):
    said = report.unfinished(ZAP_SAID.format(cut, took))
    assert (reason in said) if reason else said == ""


def test_a_scan_that_does_not_say_how_long_it_took_is_not_a_pass():
    assert report.unfinished("Job activeScan started\n")
    plan = (DAST / "plan.yaml").read_text(encoding="utf-8")
    minutes = int(re.search(r"maxScanDurationInMins: (\d+)", plan)[1])
    build = yaml.safe_load((ROOT / "cloudbuild.yaml").read_text(encoding="utf-8"))
    assert minutes * 60 <= int(build["timeout"].rstrip("s")) / 2      # the rest of the build needs its share
