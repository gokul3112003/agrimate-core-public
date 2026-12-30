"""OCR thread default follows the CPU limit the kernel enforces, not the host's core count."""
import os

import pytest

from app.reader import cpu


def _w(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text)
    return p


def test_cgroup_v2_quota(tmp_path):
    assert cpu.cgroup_cpu_limit(v2=_w(tmp_path, "a", "200000 100000\n")) == 2.0
    assert cpu.cgroup_cpu_limit(v2=_w(tmp_path, "b", "150000 100000")) == 1.5
    assert cpu.cgroup_cpu_limit(v2=_w(tmp_path, "c", "50000 100000")) == 0.5


def test_cgroup_v2_no_quota_and_garbage(tmp_path):
    assert cpu.cgroup_cpu_limit(v2=_w(tmp_path, "a", "max 100000\n")) is None
    assert cpu.cgroup_cpu_limit(v2=_w(tmp_path, "b", "banana split")) is None
    assert cpu.cgroup_cpu_limit(v2=_w(tmp_path, "c", "0 100000")) is None


def test_cgroup_v1_quota(tmp_path):
    missing = tmp_path / "none"
    q, p = _w(tmp_path, "q", "300000\n"), _w(tmp_path, "p", "100000\n")
    assert cpu.cgroup_cpu_limit(v2=missing, v1_quota=q, v1_period=p) == 3.0
    q = _w(tmp_path, "q2", "-1\n")
    assert cpu.cgroup_cpu_limit(v2=missing, v1_quota=q, v1_period=p) is None
    assert cpu.cgroup_cpu_limit(v2=missing, v1_quota=missing, v1_period=missing) is None


@pytest.mark.parametrize("quota, expected", [("100000 100000", 1), ("150000 100000", 1), ("200000 100000", 2),
                                             ("400000 100000", 4), ("1600000 100000", 4), ("50000 100000", 1)])
def test_default_threads_follow_the_quota(tmp_path, monkeypatch, quota, expected):
    monkeypatch.setattr(os, "sched_getaffinity", lambda _pid: set(range(64)))   # a big host
    assert cpu.default_ocr_threads(v2=_w(tmp_path, "m", quota)) == expected


def test_default_threads_follow_the_affinity_mask(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "sched_getaffinity", lambda _pid: {0, 1})
    assert cpu.default_ocr_threads(v2=tmp_path / "none", v1_quota=tmp_path / "n1", v1_period=tmp_path / "n2") == 2


def test_an_explicit_setting_still_wins(monkeypatch):
    seen = {}

    class Fake:
        def __init__(self, threads=None):
            seen["threads"] = threads

    import app.reader.engines as eng
    monkeypatch.setattr(eng, "RapidOcrEngine", Fake)
    monkeypatch.setenv("AGRIMATE_OCR_THREADS", "3")
    eng.get_engine.cache_clear()
    eng.get_engine("rapidocr")
    assert seen["threads"] == 3
    monkeypatch.delenv("AGRIMATE_OCR_THREADS")
    eng.get_engine.cache_clear()
    eng.get_engine("rapidocr")
    assert seen["threads"] == cpu.default_ocr_threads()
    eng.get_engine.cache_clear()
