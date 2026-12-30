"""Runs inside the ZAP container (scripts/dast/run.sh): sign in, attack the app, judge the report.

The app must run in demo mode: the scan signs in with the demo number the API publishes, and it fills that account
with listings and orders. It refuses any other server, because that one may hold real farmers' data.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import urllib.error
import urllib.request

import report

HERE = pathlib.Path(__file__).parent
WORK = pathlib.Path("/zap/wrk")
WEB, API, ML = (os.environ[k].rstrip("/") for k in ("WEB", "API", "ML"))


def call(method: str, path: str, token: str = "", **body) -> dict:
    headers = {"Content-Type": "application/json", "X-Forwarded-For": "2001:db8:1::1"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(API + path, json.dumps(body).encode() if body else None, headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:
            return json.load(answer)
    except urllib.error.HTTPError as refusal:
        sys.exit(f"THE SCAN DID NOT START: {method} {path} answered {refusal.code} {refusal.read().decode()}")


def sign_in(config: dict) -> str:
    who = {"phoneNumber": config["demoNumbers"][0], "noticeVersion": config["privacy"]["noticeVersion"], "adult": True}
    call("POST", "/auth/send-otp", **who)
    return call("POST", "/auth/verify-otp", otp=config["demoCode"], **who)["token"]


def fill(name: str, words: dict[str, str]) -> None:
    text = (HERE / name).read_text(encoding="utf-8")
    for word, value in words.items():
        text = text.replace(word, value)
    (WORK / name).write_text(text, encoding="utf-8")


def main() -> int:
    WORK.mkdir(exist_ok=True)
    config = call("GET", "/auth/config")
    if not config["demo"]:
        print(f"refusing: {API} does not run in demo mode, so it may hold real people's data")
        return 2
    token = sign_in(config)
    listing = call("POST", "/api/listings", token, crop_type="Paddy", quantity_kg=100, price_per_kg=25)
    input_id = call("GET", "/api/inputs")["inputs"][0]["input_id"]
    order = call("POST", "/api/inputs/order", token, input_id=input_id, quantity=1)
    fill("api.yaml", {"NOTICE_VERSION": config["privacy"]["noticeVersion"], "OTHER_PHONE": config["demoNumbers"][1],
                      "LISTING_ID": listing["listing"]["listing_id"], "INPUT_ID": input_id,
                      "ORDER_ID": order["order"]["id"]})
    fill("plan.yaml", {"${WEB}": WEB, "${API}": API, "${ML}": ML})
    # ZAP adds this header to every request to this host. As a variable it is in no file and no log.
    env = os.environ | {"ZAP_AUTH_HEADER_VALUE": f"Bearer {token}",
                        "ZAP_AUTH_HEADER_SITE": API.split("://")[1].split(":")[0].split("/")[0]}
    zap = subprocess.Popen(["zap.sh", "-cmd", "-silent", "-autorun", str(WORK / "plan.yaml")], env=env, text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    said = []
    for line in zap.stdout:
        print(line, end="", flush=True)
        said.append(line)
    zap.wait()
    if not (WORK / "report.json").exists():
        print("THE SCAN DID NOT WORK: ZAP stopped before its report, see above")
        return 1
    found = json.loads((WORK / "report.json").read_text(encoding="utf-8"))
    lines, ok = report.judge(found, json.loads((HERE / "accepted.json").read_text(encoding="utf-8")))
    print("\n== What ZAP found", *lines, sep="\n")
    if zap.returncode:
        print("  THE SCAN DID NOT WORK: a job or a test of plan.yaml failed, see above")
    unfinished = report.unfinished("".join(said))
    if unfinished:
        print(f"  THE SCAN DID NOT WORK: {unfinished}")
    return 0 if ok and zap.returncode == 0 and not unfinished else 1


if __name__ == "__main__":
    sys.exit(main())
