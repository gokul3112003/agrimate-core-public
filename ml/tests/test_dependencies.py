"""scripts/audit_python.py accepts CVE-2026-137940 (Pillow's ImageMath) because nothing here loads that module. Check it."""
import subprocess
import sys
from pathlib import Path

ML = Path(__file__).resolve().parents[1]
CODE = """
import sys
from fastapi.testclient import TestClient
import main
import app.synth.cards
card = open('samples/' + sys.argv[1], 'rb')
r = TestClient(main.app).post('/api/soil-plan', files={'file': card}, data={'profile_id': sys.argv[2]})
assert r.status_code == 200, r.text[:300]
assert 'PIL.ImageMath' not in sys.modules, 'PIL.ImageMath was loaded: the accepted advisory is now reachable'
"""


def test_reading_a_card_never_loads_imagemath():
    r = subprocess.run([sys.executable, "-c", CODE, "synthetic-card-1.jpg", "tn-rice-kharif-noyyal"], cwd=ML, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-1500:]
