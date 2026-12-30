"""scripts/mutation/run.py must tell a noticed fault from an unnoticed one, or its green result means nothing.
The full run (about 940 faults) is a step of its own in ci.yml and cloudbuild_checks.sh."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "mutation" / "run.py"
_spec = importlib.util.spec_from_file_location("mutation_run", SCRIPT)
M = importlib.util.module_from_spec(_spec)
sys.modules["mutation_run"] = M      # dataclasses look their own module up
_spec.loader.exec_module(M)

FAULTS = {m.key: m for f in M.TARGETS for m in M.mutants_of(f)}


@pytest.mark.parametrize("fault", [
    "dose.py: compute_doses: if not tested.contains(soil) -> if False",
    "dose.py: module: 1.0 -> 1.1",                                      # one hectare
    "profiles.py: module: 4.39 -> 4.38",
    "normalize.py: module: 0.4364 -> 0.4365",
    "service.py: build_plan: target <= 0 -> target < 0",
])
def test_the_faults_that_hurt_are_among_those_tried(fault):
    assert fault in FAULTS


def test_an_accepted_fault_exists_once_and_has_a_reason():
    accepted = json.loads(M.ACCEPTED.read_text(encoding="utf-8"))
    names = [entry["fault"] for entry in accepted]
    assert len(names) == len(set(names)) and set(names) <= set(FAULTS)
    assert all(len(entry["reason"]) > 20 for entry in accepted)


@pytest.mark.skipif(not hasattr(os, "fork"), reason="needs os.fork")
def test_a_noticed_and_an_unnoticed_fault_are_told_apart():
    # A process of its own: the faulty module must be the first `app.soil` that is imported.
    code = f"""
import os, runpy, sys
sys.dont_write_bytecode = True
run = runpy.run_path({str(SCRIPT)!r}, run_name="mutation")
os.chdir(run["ML"]); sys.path.insert(0, str(run["ML"]))
faults = {{m.key: m for f in ("dose.py", "normalize.py") for m in run["mutants_of"](f)}}
noticed = faults["dose.py: module: 1.0 -> 1.1"]
unnoticed = faults["normalize.py: printed_oxide: '' -> 'x'"]
print("LEFT", [m.key for m in run["run"]([noticed, unnoticed], 2)])
"""
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert "LEFT [\"normalize.py: printed_oxide: '' -> 'x'\"]" in out.stdout, out.stdout + out.stderr
