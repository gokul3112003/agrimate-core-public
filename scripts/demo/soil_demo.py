"""Recorded soil-card demo: a farmer signs in, photographs three cards, and the app answers each one.

    python scripts/demo/soil_demo.py --web http://localhost:3001 --api http://localhost:3000 \
        --ml http://localhost:8000 --video out/demo/run-1 --shots out/shots/run-1 \
        --out out/demo/run-1/run.json

Drives the real web app in Chromium at phone width (412 x 860), the way a judge would see it on a
phone, and records the page:

  1. sign in with the labelled demo number (no SMS is sent)
  2. a clean card (phosphorus printed as P2O5)  -> a fertilizer plan in kg and bags
  3. a card with a stain over potassium         -> the app asks for K instead of guessing;
                                                   the farmer types it, the plan follows
  4. a fee receipt                              -> refused: not a soil test report

(Without Docker: `bash scripts/stack_native.sh --demo` starts the same three services natively and runs this file;
`NATIVE=1 bash scripts/demo/run_demo.sh` does the same with RUNS and KEEP honoured.)

Every request the page makes must go to the three local services; anything else is blocked and
counted, so a run that passes also shows it needed no network. The checks compare what the
reader returned (the JSON the page received) with the label the card generator wrote
(ml/samples/labels.json). The cards are synthetic (ADR-0003): this shows the app does what it
says on these cards, not how often it reads real cards right.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "ml" / "samples"
CLEAN, STAIN, RECEIPT = "synthetic-card-3-p2o5.jpg", "synthetic-card-4-stain.jpg", "synthetic-not-a-report.jpg"
DOSE = ("nitrogen", "phosphorus", "potassium")
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # localhost: never via a proxy


def launch_options(env=None) -> dict:
    """How to start Chromium: E2E_CHROME names a browser binary to use instead of Playwright's own, and
    --no-sandbox is added when E2E_NO_SANDBOX=1 or the process runs as root (containers, CI sandboxes)."""
    env = os.environ if env is None else env
    opts: dict = {}
    if env.get("E2E_CHROME"):
        opts["executable_path"] = env["E2E_CHROME"]
    if env.get("E2E_NO_SANDBOX") == "1" or (env is os.environ and hasattr(os, "geteuid") and os.geteuid() == 0):
        opts["args"] = ["--no-sandbox"]
    return opts


def get(url: str, timeout: float = 5):
    with OPENER.open(url, timeout=timeout) as r:
        return r.status


def allowed_pattern(*bases: str) -> re.Pattern:
    """Requests may go only to these services, on loopback, on their own ports."""
    ports = "|".join(sorted({str(urllib.parse.urlsplit(b).port or 80) for b in bases}))
    return re.compile(rf"^(https?|wss?)://(localhost|127\.0\.0\.1):({ports})/")


def wait_for(what: str, fn, timeout: float, every: float = 1.0):
    end, last = time.monotonic() + timeout, None
    while time.monotonic() < end:
        try:
            last = fn()
            if last:
                return last
        except (OSError, ValueError) as e:  # stack still starting
            last = e
        time.sleep(every)
    raise TimeoutError(f"timed out waiting for {what} (last: {last!r})")


def read_values(result: dict) -> dict:
    """N, P, K as the reader returned them (printed value, None when not read)."""
    ex = result.get("extraction") or {}
    return {f: (ex.get(f) or {}).get("value") for f in DOSE}


def printed(label: dict) -> dict:
    """N, P, K as printed on the card; None where the generator drew a stain."""
    return {f: (t["value"] if t["legible"] else None) for f, t in ((f, label["fields"][f]) for f in DOSE)}


def summarize(res: dict, labels: dict) -> dict:
    """Checks and numbers for one run, from the plan responses the page received.

    res keys: clean, stain, stain_answer, receipt (each the JSON of POST /api/soil-plan, or None),
    plus answer_value (what was typed for potassium)."""
    clean, stain, answer, receipt = (res.get(k) or {} for k in ("clean", "stain", "stain_answer", "receipt"))
    want_clean, want_stain = printed(labels[CLEAN]), printed(labels[STAIN])
    got_clean, got_stain = read_values(clean), read_values(stain)
    stain_q = sorted(q["field"] for q in stain.get("questions", []))
    plans = [r for r in (clean, answer) if r.get("status") == "plan"]
    checks = [
        ("clean card: a plan", clean.get("status") == "plan", clean.get("status")),
        ("clean card: N, P, K read exactly as printed", got_clean == want_clean,
         f"read {got_clean}, card {want_clean}"),
        ("clean card: the plan lists products in kg and bags",
         bool((clean.get("plan") or {}).get("products")), len((clean.get("plan") or {}).get("products") or [])),
        ("stained card: asks for potassium only, gives no doses", stain.get("status") == "needs_input"
         and stain_q == ["potassium"] and not stain.get("plan"), f"{stain.get('status')} {stain_q}"),
        ("stained card: N and P read exactly as printed, K left empty", got_stain == want_stain,
         f"read {got_stain}, card {want_stain}"),
        ("stained card: plan after the farmer types K", answer.get("status") == "plan", answer.get("status")),
        ("receipt: refused, no plan", receipt.get("status") == "rejected" and not receipt.get("plan"),
         receipt.get("status")),
        ("values come from the photo, not demo fixtures",
         all(r.get("demo") is False for r in (clean, stain, receipt)),
         [r.get("demo") for r in (clean, stain, receipt)]),
        ("read offline on this machine", all((r.get("reader") or {}).get("engine") for r in (clean, stain)),
         [(r.get("reader") or {}).get("engine") for r in (clean, stain)]),
        ("every plan names its source and page", bool(plans) and all(
            (r["plan"] or {}).get("source_url") and (r["plan"] or {}).get("source_page") for r in plans),
         [(r.get("plan") or {}).get("source") for r in plans]),
    ]
    numbers = {
        "reader_total_ms": {k: ((res.get(k) or {}).get("reader") or {}).get("timings_ms", {}).get("total")
                            for k in ("clean", "stain", "receipt")},
        "stain_answer_typed": res.get("answer_value"),
        "clean_products": [(p["name"], p["kg"], p["bags"]) for p in (clean.get("plan") or {}).get("products", [])],
    }
    return {"checks": [{"name": n, "ok": bool(ok), "detail": str(d)} for n, ok, d in checks], "numbers": numbers}


def to_mp4(src: Path, dst: Path) -> bool:
    if not shutil.which("ffmpeg"):
        return False
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-c:v", "libx264", "-pix_fmt", "yuv420p",
           "-crf", "23", "-movflags", "+faststart", str(dst)]
    return subprocess.run(cmd, check=False).returncode == 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--web", default="http://localhost:3001")
    ap.add_argument("--api", default="http://localhost:3000")
    ap.add_argument("--ml", default="http://localhost:8000")
    ap.add_argument("--video", type=Path, help="directory for demo.webm and, with ffmpeg, demo.mp4")
    ap.add_argument("--shots", type=Path, help="directory for screenshots")
    ap.add_argument("--out", type=Path, required=True, help="run.json")
    ap.add_argument("--timeout", type=float, default=180, help="seconds to wait for the stack")
    a = ap.parse_args(argv)

    from playwright.sync_api import sync_playwright

    labels = json.loads((SAMPLES / "labels.json").read_text())
    t0 = time.monotonic()
    marks: dict[str, float] = {}
    mark = lambda name: marks.__setitem__(name, round(time.monotonic() - t0, 2))  # noqa: E731
    blocked: list[str] = []
    page_errors: list[str] = []
    console_errors: list[str] = []
    ui_fail: list[dict] = []
    res: dict = {}
    allowed = allowed_pattern(a.web, a.api, a.ml)

    wait_for("the API", lambda: get(a.api + "/health") == 200, a.timeout)
    wait_for("the reader", lambda: get(a.ml + "/health") == 200, a.timeout)
    wait_for("the web app", lambda: get(a.web + "/") == 200, a.timeout)
    mark("stack_ready")

    if a.shots:
        a.shots.mkdir(parents=True, exist_ok=True)
    vid_tmp = (a.video / ".raw") if a.video else None
    size = {"width": 412, "height": 860}

    with sync_playwright() as pw:
        browser = pw.chromium.launch(**launch_options())
        kw = {"viewport": size}
        if vid_tmp:
            kw |= {"record_video_dir": str(vid_tmp), "record_video_size": size}
        ctx = browser.new_context(**kw)

        def gate(route, request):
            if allowed.match(request.url):
                return route.continue_()
            blocked.append(request.url)
            return route.abort()

        ctx.route("**/*", gate)
        page = ctx.new_page()
        page.on("pageerror", lambda e: page_errors.append(str(e)))
        page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)

        def shot(label):
            if a.shots:
                page.screenshot(path=str(a.shots / f"{label}.png"))

        def ui_wait(selector, name, timeout=15_000):
            """Wait for the page to show something; record a failed check instead of crashing."""
            try:
                page.locator(selector).first.wait_for(timeout=timeout)
                return True
            except Exception as e:  # noqa: BLE001 - Playwright TimeoutError; reported in run.json
                ui_fail.append({"name": name, "error": str(e).splitlines()[0]})
                shot(f"fail-{re.sub(r'[^a-z0-9]+', '-', name.lower())}")
                return False

        def plan_request(click, key):
            """Click, and keep the JSON the page got back from POST /api/soil-plan."""
            with page.expect_response(lambda r: urllib.parse.urlsplit(r.url).path.rstrip("/") == "/api/soil-plan"
                                      and r.request.method == "POST", timeout=120_000) as info:
                t = time.monotonic()
                click()
            res[key] = info.value.json()
            res[key + "_wall_ms"] = round((time.monotonic() - t) * 1000)

        def fresh_form():
            page.goto(a.web + "/soil-report")
            page.locator("#profile option").first.wait_for(state="attached")

        def upload(card, key, settle=1200):
            fresh_form()
            page.set_input_files("#file", str(SAMPLES / card))
            button = page.get_by_role("button", name="Make my plan")
            button.scroll_into_view_if_needed()
            page.wait_for_timeout(settle)  # the photo preview on screen before the click
            shot(f"{key}-photo")
            plan_request(button.click, key)
            result = page.get_by_test_id("plan-result")
            result.wait_for(timeout=30_000)
            result.evaluate("el => el.scrollIntoView({block: 'start'})")
            return result

        def steps():
            # 1. Sign in with the labelled demo number.
            page.goto(a.web + "/sign-in?next=/soil-report")
            banner = page.get_by_test_id("demo-banner")
            banner.wait_for(timeout=30_000)
            mark("sign_in_page")
            code = (re.search(r"code\s+(\d{6})", banner.inner_text()) or [None, None])[1]
            if not code:
                raise RuntimeError("the demo banner shows no code")
            banner.get_by_role("button").nth(1).click()
            # Since ADR-0011 no code is sent until the privacy notice is accepted (unticked by default).
            page.get_by_role("checkbox", name=re.compile("privacy notice")).check()
            page.wait_for_timeout(1000)
            shot("01-sign-in")
            page.get_by_role("button", name="Send code").click()
            page.get_by_label(re.compile("6-digit code")).fill(code)
            mark("code_sent")
            page.wait_for_timeout(800)
            page.get_by_role("button", name="Sign in").click()
            page.wait_for_url(re.compile("soil-report"), timeout=30_000)
            mark("signed_in")

            # 2. A clean card: a plan in kg and bags; open "How the card was read".
            upload(CLEAN, "clean")
            mark("clean_done")
            ui_wait('[data-testid="plan-result"][data-status="plan"]', "clean card shows a plan")
            page.wait_for_timeout(3000)
            shot("02-clean-plan")
            if ui_wait('[data-testid="reader-panel"]', "clean card shows how it was read"):
                panel = page.get_by_test_id("reader-panel")
                panel.locator("summary").click()
                panel.evaluate("el => el.scrollIntoView({block: 'start'})")
                page.wait_for_timeout(2500)
                shot("03-clean-reader")

            # 3. A stain over potassium: the app asks; the farmer types what the card printed.
            upload(STAIN, "stain")
            mark("stain_done")
            ui_wait('[data-testid="plan-result"][data-status="needs_input"]', "stained card asks a question")
            page.wait_for_timeout(3000)
            shot("04-stain-asks")
            res["answer_value"] = labels[STAIN]["fields"]["potassium"]["value_text"]
            page.get_by_label("potassium value").fill(res["answer_value"])
            page.wait_for_timeout(1200)
            plan_request(page.get_by_role("button", name="Continue").click, "stain_answer")
            mark("stain_answered")
            ui_wait('[data-testid="plan-result"][data-status="plan"]', "stained card shows a plan after K is typed")
            page.get_by_test_id("plan-result").evaluate("el => el.scrollIntoView({block: 'start'})")
            page.wait_for_timeout(3000)
            shot("05-stain-plan")

            # 4. A receipt: refused.
            upload(RECEIPT, "receipt")
            mark("receipt_done")
            ui_wait('[data-testid="plan-result"][data-status="rejected"]', "receipt is refused on screen")
            page.wait_for_timeout(3000)
            shot("06-receipt-refused")

        error = None
        try:
            steps()
        except Exception as e:  # noqa: BLE001 - recorded in run.json with a screenshot
            error = f"{type(e).__name__}: {str(e).splitlines()[0] if str(e) else ''}"
            try:
                shot("fail")
            except Exception:  # noqa: BLE001 - best effort while failing
                pass
        video = page.video
        ctx.close()  # finishes writing the video
        video_path = video.path() if video else None
        browser.close()

    files = {}
    if a.video and video_path:
        a.video.mkdir(parents=True, exist_ok=True)
        dst = a.video / "demo.webm"
        Path(video_path).replace(dst)
        files["webm"] = dst.name
        shutil.rmtree(vid_tmp, ignore_errors=True)
        if to_mp4(dst, a.video / "demo.mp4"):
            files["mp4"] = "demo.mp4"

    out = {"synthetic_cards": True, "seconds_total": round(time.monotonic() - t0, 1), "marks_s": marks,
           "wall_ms": {k: res.get(k + "_wall_ms") for k in ("clean", "stain", "stain_answer", "receipt")},
           "blocked_requests": blocked, "page_errors": page_errors, "console_errors": console_errors,
           "ui_failures": ui_fail, "files": files}
    if error:
        out |= {"passed": False, "error": error,
                "responses": {k: res.get(k) for k in ("clean", "stain", "stain_answer", "receipt")}}
    else:
        s = summarize(res, labels)
        ui_names = ("clean card shows a plan", "clean card shows how it was read", "stained card asks a question",
                    "stained card shows a plan after K is typed", "receipt is refused on screen")
        failed_ui = {f["name"] for f in ui_fail}
        s["checks"] += [{"name": f"screen: {n}", "ok": n not in failed_ui, "detail": ""} for n in ui_names]
        s["checks"] += [{"name": "the browser sent nothing off this machine", "ok": not blocked, "detail": str(len(blocked))},
                        {"name": "no page error", "ok": not page_errors, "detail": "; ".join(page_errors)[:300]}]
        out |= {"passed": all(c["ok"] for c in s["checks"]), **s}
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(out, indent=2) + "\n")
    if error:
        print("FAIL -", error, "-", a.out)
        return 1
    for c in out["checks"]:
        print(("ok   " if c["ok"] else "FAIL ") + c["name"] + (f"  ({c['detail']})" if not c["ok"] else ""))
    print(f"{sum(c['ok'] for c in out['checks'])}/{len(out['checks'])} checks, {out['seconds_total']} s, {a.out}")
    return 0 if out["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
