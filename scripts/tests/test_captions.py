"""Caption formatting, timing, verbatim narration and stale-file checks."""
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import make_captions as captions  # noqa: E402


def script(first='0:00', boundary='2:30', end='6:00', narration=None):
    text = narration or ('One synthetic example has two point eight bags, with words to preserve. '
                         'A longer sentence has enough words to need more than two short caption lines, '
                         'then another clause follows with its own words and punctuation.')
    return (f'## {first} to {boundary} — First\n**Narration:** “{text}”\n'
            '**On-screen shot:** Exclude this subtitle.\n'
            f'## {boundary} to {end} — Second\n**Narration:** “A final sentence.\n\n'
            '“Another paragraph keeps its words.”\n**Action hold:** Exclude this too.\n')


def milliseconds(value):
    h, m, s, ms = map(int, re.split('[:,]', value))
    return ((h * 60 + m) * 60 + s) * 1000 + ms


def read_cues(srt):
    cues = []
    for index, block in enumerate(srt.strip().split('\n\n'), 1):
        number, timing, *lines = block.splitlines()
        assert number == str(index)
        assert re.fullmatch(r'\d{2}:\d{2}:\d{2},\d{3} --> \d{2}:\d{2}:\d{2},\d{3}', timing)
        start, end = map(milliseconds, timing.split(' --> '))
        cues.append((start, end, lines))
    return cues


@pytest.mark.parametrize('markdown', [script(), captions.SOURCE.read_text(encoding='utf-8')],
                         ids=['synthetic', 'real-script'])
def test_format_timing_boundaries_and_verbatim_words(tmp_path, markdown):
    source = tmp_path / 'script.md'
    source.write_text(markdown, encoding='utf-8')
    markdown = source.read_text(encoding='utf-8')
    sections = captions.parse_sections(markdown)
    cues = read_cues(captions.build_srt(markdown))
    assert cues[0][0] == 0 and cues[-1][1] == 360000
    assert all(left[1] == right[0] for left, right in zip(cues, cues[1:]))
    for section in sections:
        inside = [cue for cue in cues if section.start <= cue[0] < section.end]
        assert inside[0][0] == section.start and inside[-1][1] == section.end
        assert all(end <= section.end for _, end, _ in inside)
        assert ' '.join(' '.join(lines) for _, _, lines in inside).split() == section.narration.split()
    for start, end, lines in cues:
        assert end - start >= 1000
        assert 1 <= len(lines) <= 2
        assert all(0 < len(line) <= 42 for line in lines)


def test_split_prefers_sentences_then_commas_then_words():
    assert captions.split_cues('First sentence. Second sentence.') == [['First sentence.'], ['Second sentence.']]
    clause = 'These whole words fill up a longer clause before a comma,'
    cues = captions.split_cues(clause + ' then the final clause has more words.')
    assert cues[0][-1].endswith(',')
    assert ' '.join(' '.join(cue) for cue in cues) == clause + ' then the final clause has more words.'


@pytest.mark.parametrize('markdown, message', [
    (script().replace('## 2:30', '## 2:29'), 'overlap'),
    (script().replace('## 2:30', '## 2:31'), 'gap'),
    (script(first='0:01'), 'gap'),
    (script(end='4:59'), '300 to 420'),
    (script(end='7:01'), '300 to 420'),
    (script().replace('**Narration:**', '**Other:**', 1), 'missing narration'),
    (script().replace('“A final sentence.\n\n“Another paragraph keeps its words.”', '“”'), 'missing narration'),
    (script(boundary='0:00'), 'end must follow start'),
    ('No timed sections', 'No timed sections'),
])
def test_invalid_script_fails_clearly(tmp_path, markdown, message):
    source = tmp_path / 'invalid.md'
    source.write_text(markdown, encoding='utf-8')
    with pytest.raises(ValueError, match=message):
        captions.build_srt(source.read_text(encoding='utf-8'))


@pytest.mark.parametrize('end', ['5:00', '7:00'])
def test_duration_limits_are_inclusive(tmp_path, end):
    source = tmp_path / 'limits.md'
    source.write_text(script(end=end), encoding='utf-8')
    assert captions.build_srt(source.read_text(encoding='utf-8'))


def test_proportional_timing_and_minimum():
    assert captions.cue_durations([2, 3, 5], 10000) == [2000, 3000, 5000]
    assert captions.cue_durations([1, 9], 5000) == [1000, 4000]
    assert sum(captions.cue_durations([1, 1, 1], 10000)) == 10000
    with pytest.raises(ValueError, match='minimum 1.0 s'):
        captions.cue_durations([1, 1], 1500)
    with pytest.raises(ValueError, match='word longer than 42'):
        captions.split_cues('x' * 43)


def run_cli(*args):
    return subprocess.run([sys.executable, str(ROOT / 'scripts/make_captions.py'), *map(str, args)],
                          capture_output=True, text=True, cwd=ROOT)


def test_check_real_file_and_modified_copy(tmp_path):
    assert run_cli('--check').returncode == 0
    source = tmp_path / 'script.md'
    source.write_text(script(), encoding='utf-8')
    output = tmp_path / 'captions.srt'
    args = ('--source', source, '--output', output)
    assert run_cli(*args, '--check').returncode == 1
    assert run_cli(*args).returncode == 0
    assert run_cli(*args, '--check').returncode == 0
    output.write_text(output.read_text(encoding='utf-8').replace('synthetic', 'changed'), encoding='utf-8')
    stale = run_cli(*args, '--check')
    assert stale.returncode == 1 and 'Captions differ' in stale.stderr
    source.write_text('No sections', encoding='utf-8')
    invalid = run_cli(*args)
    assert invalid.returncode == 1 and 'Caption error: No timed sections' in invalid.stderr
