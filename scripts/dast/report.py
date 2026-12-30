"""Judge a ZAP report: print every alert, and fail on any that accepted.json does not explain.

    python scripts/dast/report.py <report.json> [accepted.json]

An alert is accepted for one ZAP rule on one group of addresses, with a reason. A new address, or the same rule
somewhere else, fails. An entry that matches nothing fails too: the hole it excused is gone, so it must go.
Informational alerts are listed and never fail. A scan that saw nothing has nothing to report, so the tests in
plan.yaml check that it was signed in and that the app accepted what it sent.
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

RISK = {"3": "HIGH", "2": "MEDIUM", "1": "LOW", "0": "info"}


def judge(report: dict, accepted: list[dict]) -> tuple[list[str], bool]:
    """Lines to print, and whether the scan passes."""
    lines, bad, used = [], 0, set()
    alerts = [a for site in report["site"] for a in site["alerts"]]
    for alert in sorted(alerts, key=lambda a: (-int(a["riskcode"]), a["alertRef"])):
        rule, risk = alert["alertRef"], RISK[alert["riskcode"]]
        open_, reasons = [], {}
        for hit in alert["instances"]:
            entry = next((n for n, e in enumerate(accepted) if e["rule"] == rule
                          and re.fullmatch(e["url"], hit["uri"]) and re.fullmatch(e.get("param", ".*"), hit["param"])),
                         None)
            if entry is None:
                open_.append(hit)
            else:
                used.add(entry)
                reasons[entry] = reasons.get(entry, 0) + 1
        for entry, count in sorted(reasons.items()):
            lines.append(f"  accepted {risk}: {alert['alert']} [{rule}], {count} times: {accepted[entry]['reason']}")
        if open_:
            fails = alert["riskcode"] != "0"
            bad += fails
            lines.append(f"  {'FIX ' if fails else ''}{risk}: {alert['alert']} [{rule}], {len(open_)} times")
            lines += [f"      {h['method']} {h['uri'][:160]} {h['param'][:60]} {h['evidence'][:80] or h['attack'][:200]!r}"
                      for h in open_[:5 if fails else 1]]
    for n, entry in enumerate(accepted):
        if n not in used:
            bad += 1
            lines.append(f"  REMOVE from accepted.json: {entry['rule']} on {entry['url']} matched nothing")
    return lines, not bad


def unfinished(said: str) -> str:
    """Why the attack did not get to its end, from what ZAP printed, or "" if it did.

    ZAP drops the rules it has no time left for, counts that as a success and says so in one word. The first build on
    Google ran out of its 25 minutes that way, with the website only partly attacked.
    """
    limit = re.search(r"Job activeScan set maxScanDurationInMins = (\d+)", said)
    end = re.search(r"Job activeScan finished, time taken: (\d+):(\d+):(\d+)", said)
    if not limit or not end:
        return "ZAP did not say how long the attack took"
    hours, minutes, seconds = map(int, end.groups())
    if "Job activeScan terminated" in said or hours * 60 + minutes + seconds / 60 >= int(limit[1]):
        return (f"the attack ran out of its {limit[1]} minutes and left out the rest. "
                "Use a faster machine or raise maxScanDurationInMins in plan.yaml")
    return ""


def main() -> int:
    report = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
    path = pathlib.Path(sys.argv[2] if len(sys.argv) > 2 else pathlib.Path(__file__).with_name("accepted.json"))
    lines, ok = judge(report, json.loads(path.read_text(encoding="utf-8")))
    print("\n".join(lines) or "  no alerts")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
