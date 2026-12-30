"""Submission guardrails: length, evidence, claims and a timed video run sheet."""
import re
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs" / "hackathon"
ABSTRACT = DOCS / "KJSCE_ABSTRACT.md"
VIDEO = DOCS / "KJSCE_VIDEO_SCRIPT.md"
PACK = (ABSTRACT, VIDEO, DOCS / "PRIOR_WORK.md")
SOURCES = (ROOT / "docs/mvp/METRICS_CARD.md", *sorted((ROOT / "docs/mvp/results").glob("*.json")))
NUMBER = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][+-]?\d+)?")
CITATION = re.compile(r"\[docs/[^\]\n]+\]")
SEGMENT = re.compile(r"^## (\d+):([0-5]\d) to (\d+):([0-5]\d) — .+$", re.MULTILINE)
BANNED = ("real-time", "guaranteed", "certified", "100% accurate", "zero error",
          "government-approved", "clinically")


def numbers(text):
    return {Decimal(m.group().replace(",", "")) for m in NUMBER.finditer(text)}


def evaluation(text):
    match = re.search(r"^## Evaluation\s*\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    assert match and match[1].strip(), "Missing or empty evaluation section"
    return match[1]


def evaluation_prose(text):
    # File names and paths are citations, not measured values.
    text = CITATION.sub("", text)
    # Only explicit non-measurement exceptions from the brief are ignored.
    text = re.sub(r"(?m)^#{1,6} \d+(?:\.\d+)*[.)]?\s+", "", text)
    text = re.sub(r"\b(?:19|20)\d{2}\b|\b24-hour\b", "", text)
    return re.sub(r"\b(?:6\s+(?:A4\s+)?pages|2,?400\s+words)\b", "", text)


def unsupported_numbers(text, sources):
    allowed = set().union(*(numbers(source) for source in sources))
    return numbers(evaluation_prose(text)) - allowed


def evidence_problems(line, sources):
    """A line with measured values must cite metrics/results files that contain every value.

    One citation per table row keeps the abstract readable; the values are
    still checked against the cited files only, so an unrelated file cannot
    justify a number.
    """
    values = numbers(evaluation_prose(line))
    if not values:
        return []
    cited = re.findall(r"\[(docs/[^\]\n]+)\]", line)
    if not cited:
        return [f"No source cited: {line}"]
    outside = [path for path in cited if path not in sources]
    if outside:
        return [f"Source outside metrics/results: {path}" for path in outside]
    allowed = set().union(*(numbers(sources[path]) for path in cited))
    missing = sorted(values - allowed)
    return [f"{missing} not in {cited}: {line}"] if missing else []


def segment_times(text):
    return [(int(a) * 60 + int(b), int(c) * 60 + int(d)) for a, b, c, d in SEGMENT.findall(text)]


def test_abstract_word_limit():
    count = len(ABSTRACT.read_text().split())
    assert 0 < count <= 2400, f"Abstract has {count} whitespace-separated words"


def test_evaluation_numbers_have_permitted_evidence():
    section = evaluation(ABSTRACT.read_text())
    sources = {p.relative_to(ROOT).as_posix(): p.read_text() for p in SOURCES}
    assert not unsupported_numbers(section, sources.values())
    problems = [p for line in section.splitlines() for p in evidence_problems(line, sources)]
    assert not problems, problems


def test_evidence_problems_per_line():
    sources = {"docs/mvp/METRICS_CARD.md": "5 runs, 17 checks", "docs/mvp/results/a.json": "760"}
    assert not evidence_problems("| 5 of 5 runs; 17 checks | [docs/mvp/METRICS_CARD.md] |", sources)
    assert evidence_problems("| 5 of 5 runs |", sources) == ["No source cited: | 5 of 5 runs |"]
    # 760 exists in another file, but not in the file this line cites.
    assert evidence_problems("Peak 760 MiB [docs/mvp/METRICS_CARD.md]", sources)
    assert evidence_problems("5 runs [docs/HACKATHON_PITCH.md]", sources)


@pytest.mark.parametrize("path", PACK, ids=lambda p: p.name)
def test_no_banned_claims(path):
    text = path.read_text().casefold()
    assert not [phrase for phrase in BANNED if phrase in text]


def test_video_duration_and_segment_fields():
    text = VIDEO.read_text()
    times = segment_times(text)
    assert times, "No parseable video segments"
    assert times[0][0] == 0
    assert all(end > start for start, end in times)
    assert all(left[1] == right[0] for left, right in zip(times, times[1:])), "Gap or overlap"
    total = sum(end - start for start, end in times)
    assert 330 <= total <= 390, f"Video lasts {total} seconds"
    headings = list(SEGMENT.finditer(text))
    for i, heading in enumerate(headings):
        end = headings[i + 1].start() if i + 1 < len(headings) else len(text)
        body = text[heading.end():end]
        assert "**On-screen shot:**" in body and "**Narration:**" in body


@pytest.mark.parametrize("value", ["987654.321", "8.7654321", "1,234,567", "9.87654321e8"])
def test_evidence_guard_rejects_invented_numbers(value):
    assert unsupported_numbers(f"Observed {value} [docs/mvp/results/2026-12-09-run-1.json]", ["5 17 300"])


def test_evidence_guard_ignores_only_submission_metadata():
    assert not unsupported_numbers("2026; 24-hour; 6 pages; 2,400 words\n### 2.1 Scope", [""])
    assert unsupported_numbers("24 fields; 2400 observations; 6 seconds", [""]) == {Decimal(24), Decimal(2400), Decimal(6)}


def test_evidence_guard_matches_numeric_tokens_not_substrings():
    assert unsupported_numbers("51.1", ["151.19 5.11"]) == {Decimal("51.1")}
    assert not unsupported_numbers("3,907", ["3907.0"])


def test_video_time_parser_does_not_count_summary_as_a_segment():
    text = "Target 6:00 (360 seconds)\n## 0:00 to 3:00 — Demo\n## 3:00 to 6:00 — Method\n"
    assert segment_times(text) == [(0, 180), (180, 360)]
