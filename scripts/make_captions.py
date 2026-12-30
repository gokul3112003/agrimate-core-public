#!/usr/bin/env python3
"""Build verbatim KJSCE captions using only the Python standard library."""
import argparse
import re
import sys
import textwrap
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs/hackathon/KJSCE_VIDEO_SCRIPT.md"
OUTPUT = ROOT / "docs/hackathon/captions/KJSCE_VIDEO.en.srt"
HEADING = re.compile(r"^## (\d+):([0-5]\d) to (\d+):([0-5]\d) — .+$", re.MULTILINE)


@dataclass
class Section:
    start: int
    end: int
    narration: str


def parse_sections(markdown):
    headings = list(HEADING.finditer(markdown))
    if not headings:
        raise ValueError("No timed sections found")
    sections = []
    for i, heading in enumerate(headings):
        a, b, c, d = map(int, heading.groups())
        start, end = (a * 60 + b) * 1000, (c * 60 + d) * 1000
        previous = sections[-1].end if sections else 0
        if start != previous:
            raise ValueError(f"Section {i + 1}: {'overlap' if start < previous else 'gap'}")
        if end <= start:
            raise ValueError(f"Section {i + 1}: end must follow start")
        stop = headings[i + 1].start() if i + 1 < len(headings) else len(markdown)
        body = markdown[heading.end():stop]
        match = re.search(r'\*\*Narration:\*\*\s*“(.*?)”', body, re.DOTALL)
        if not match or not match[1].strip():
            raise ValueError(f"Section {i + 1}: missing narration in curly quotes")
        # A continued quoted paragraph repeats the opening quote in the script.
        narration = re.sub(r'\n\s*\n“', ' ', match[1])
        sections.append(Section(start, end, ' '.join(narration.split())))
    total = sections[-1].end
    if not 300000 <= total <= 420000:
        raise ValueError(f"Total duration {total / 1000:g}s is outside 300 to 420 seconds")
    return sections


def wrap(text):
    if any(len(word) > 42 for word in text.split()):
        raise ValueError("Narration contains a word longer than 42 characters")
    return textwrap.wrap(text, width=42, break_long_words=False, break_on_hyphens=False)


def split_cues(text):
    """Prefer sentence boundaries, then commas or semicolons, then whole words.

    A long sentence is packed greedily: each cue takes as many words as fit in
    two lines, cut at the last comma or semicolon inside that span; with no such
    mark, the cut balances the last two cues instead of leaving a short tail.
    """
    cues = []
    for sentence in re.split(r'(?<=[.!?])\s+', text):
        remaining = sentence.split()
        while remaining:
            if len(wrap(' '.join(remaining))) <= 2:
                cues.append(wrap(' '.join(remaining)))
                break
            capacity = 1
            while capacity < len(remaining) and len(wrap(' '.join(remaining[:capacity + 1]))) <= 2:
                capacity += 1
            marks = [i for i in range(1, capacity + 1) if remaining[i - 1].endswith((',', ';'))]
            cut = marks[-1] if marks else capacity
            if not marks:
                fits = [i for i in range(1, capacity + 1) if len(wrap(' '.join(remaining[i:]))) <= 2]
                if fits:
                    cut = min(fits, key=lambda i: abs(len(remaining) - 2 * i))
            cues.append(wrap(' '.join(remaining[:cut])))
            remaining = remaining[cut:]
    return cues


def cue_durations(weights, duration):
    """Allocate by word count, clamping short cues to the one-second minimum."""
    if duration < 1000 * len(weights):
        raise ValueError("Section is too short for a minimum 1.0 s per cue")
    remaining = set(range(len(weights)))
    durations = [0] * len(weights)
    available = duration
    while remaining:
        total = sum(weights[i] for i in remaining)
        short = {i for i in remaining if available * weights[i] < 1000 * total}
        if not short:
            # Cumulative rounding preserves the exact section end in milliseconds.
            elapsed = words = 0
            for i in sorted(remaining):
                words += weights[i]
                boundary = round(available * words / total)
                durations[i] = boundary - elapsed
                elapsed = boundary
            break
        for i in short:
            durations[i] = 1000
        available -= 1000 * len(short)
        remaining -= short
    return durations


def timestamp(milliseconds):
    seconds, ms = divmod(milliseconds, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def build_srt(markdown):
    blocks = []
    for section in parse_sections(markdown):
        cues = split_cues(section.narration)
        durations = cue_durations([len(' '.join(cue).split()) for cue in cues], section.end - section.start)
        start = section.start
        for lines, duration in zip(cues, durations):
            end = start + duration
            blocks.append(f"{len(blocks) + 1}\n{timestamp(start)} --> {timestamp(end)}\n" + '\n'.join(lines))
            start = end
    return '\n\n'.join(blocks) + '\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=SOURCE)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    parser.add_argument('--check', action='store_true', help='fail if the SRT differs from a fresh build')
    args = parser.parse_args(argv)
    try:
        result = build_srt(args.source.read_text(encoding='utf-8'))
        if args.check:
            if not args.output.exists() or args.output.read_bytes() != result.encode('utf-8'):
                print(f"Captions differ: {args.output}; run scripts/make_captions.py", file=sys.stderr)
                return 1
            print(f"Captions match: {args.output}")
        else:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(result, encoding='utf-8', newline='\n')
    except (ValueError, OSError) as exc:
        print(f"Caption error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
