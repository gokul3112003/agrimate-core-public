"""agrimate: soil card -> fertilizer bags, from the terminal, offline.

    agrimate plan card.jpg --profile tn-rice-kharif-noyyal --area 2 --unit acre
    agrimate read card.jpg --json
    agrimate profiles
    agrimate synth --out data/synth-test --n 200 --split test
    agrimate eval data/synth-test
    agrimate bench --image samples/card-01.jpg
"""
from __future__ import annotations

import json
import os
import sys

# Before `bench` or `read` can import onnxruntime: no usage telemetry (see reader/engines.py).
os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")
from pathlib import Path
from typing import Optional

import typer

app = typer.Typer(add_completion=False, no_args_is_help=True,
                  help="Soil Health Card to fertilizer bags. Runs offline on CPU.")


def _read(image: Path, engine: Optional[str], tau: Optional[float]):
    from .reader.engines import get_engine
    from .reader.preprocess import InvalidImage
    from .reader.reader import UnsupportedForOffline, read_card

    try:
        return read_card(image.read_bytes(), engine=get_engine(engine), tau=tau)
    except (InvalidImage, UnsupportedForOffline) as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(2)


@app.command()
def read(image: Path = typer.Argument(..., exists=True, dir_okay=False),
         engine: Optional[str] = typer.Option(None, help="rapidocr (default) or tesseract"),
         tau: Optional[float] = typer.Option(None, help="OCR confidence threshold"),
         as_json: bool = typer.Option(False, "--json", help="print JSON")):
    """Read a card photo and print what was read and what was refused."""
    r = _read(image, engine, tau)
    if as_json:
        typer.echo(json.dumps({"extraction": r.extraction.model_dump(), "reader": r.block()}, indent=2))
        return
    ex = r.extraction
    typer.echo(f"soil test report: {ex.is_soil_test_report}   engine: {r.engine}   tau: {r.tau}   "
               f"ocr: {r.timings_ms.get('ocr')} ms")
    for f in ("nitrogen", "phosphorus", "potassium", "ph", "ec", "organic_carbon"):
        ev, note = getattr(ex, f), r.fields.get(f, {})
        if ev.value is not None and ev.legible:
            typer.echo(f"  {f:15s} {ev.value:g} {ev.unit or ''}   ({ev.printed_label})")
        elif note.get("state") == "absent":
            typer.echo(f"  {f:15s} not found on the card")
        else:
            typer.echo(f"  {f:15s} REFUSED: {note.get('reason')} - {note.get('detail')}")


@app.command()
def plan(image: Path = typer.Argument(..., exists=True, dir_okay=False),
         profile: str = typer.Option("tn-rice-kharif-noyyal", help="see `agrimate profiles`"),
         target: Optional[float] = typer.Option(None, help="yield target, q/ha (default: the profile's tested target)"),
         area: float = typer.Option(1.0), unit: str = typer.Option("acre", help="acre or ha"),
         lang: str = typer.Option("en"), engine: Optional[str] = typer.Option(None),
         as_json: bool = typer.Option(False, "--json")):
    """Read a card and print the fertilizer plan, or the questions it needs answered first."""
    from .soil.service import build_plan

    r = _read(image, engine, None)
    res = build_plan(extraction=r.extraction, overrides={}, profile_id=profile, target_q_ha=target,
                     area=area, area_unit=unit, lang=lang)
    if as_json:
        out = res.model_dump()
        out["reader"] = r.block()
        typer.echo(json.dumps(out, indent=2, default=str))
        return
    if res.status != "plan":
        typer.echo(f"No plan yet ({res.status}). Answer these first:")
        for q in res.questions:
            typer.echo(f"  - {q.field}: {q.message}")
        raise typer.Exit(1)
    p = res.plan
    typer.echo(p.summary)
    for line in p.lines:
        typer.echo(f"  {line}")
    for w in p.warnings:
        typer.echo(f"  warning: {w}")
    typer.echo(f"Source: {p.source}, p. {p.source_page}")
    typer.echo(p.disclaimer)


@app.command()
def profiles():
    """List the STCR equation sets the engine can use."""
    from .soil.profiles import PROFILES

    for p in PROFILES.values():
        typer.echo(f"{p.id:32s} {p.crop} {p.variety:10s} {p.season:6s} target {p.target_q_ha:g} q/ha  "
                   f"({', '.join(p.districts)})")


@app.command()
def synth(out: Path = typer.Option(...), n: int = typer.Option(200), seed: int = typer.Option(1),
          split: str = typer.Option("dev", help="dev (tune) or test (report)"),
          layout: str = typer.Option("simple", help="simple, national (the government card, redrawn) or lowered (P₂O₅ with small digits)")):
    """Write a seeded synthetic card set. CI regression only: not evidence of real-card accuracy."""
    from .synth.cards import write_dataset

    path = write_dataset(out, n, seed, split, layout)
    typer.echo(f"wrote {n} synthetic cards: {path}")


@app.command(name="eval")
def eval_(dataset: Path = typer.Argument(..., exists=True, file_okay=False),
          engine: str = typer.Option("rapidocr"), tau: Optional[float] = typer.Option(None),
          limit: Optional[int] = typer.Option(None),
          out: Path = typer.Option(Path("eval/results"), help="results directory"),
          max_silent_upper: Optional[float] = typer.Option(
              None, help="fail (exit 1) if the dose-field silent-error 95% upper bound exceeds this"),
          min_coverage: Optional[float] = typer.Option(
              None, help="fail (exit 1) if fewer of the dose fields than this are read: a reader that reads nothing "
                         "makes no error")):
    """Score the reader on a labelled card set (ADR-0003) and write a results file."""
    from .eval.harness import evaluate, write_results

    def progress(i, n):
        if i % 25 == 0 or i == n:
            typer.echo(f"  {i}/{n}", err=True)

    res = evaluate(dataset, reader=engine, tau=tau, limit=limit, progress=progress)
    path = write_results(res, out)
    m = res["metrics"]
    d = m["dose_fields"]
    se = d["silent_error_rate"]
    typer.echo(f"{res['dataset']['kind']} {res['dataset'].get('split')} n={res['dataset']['cards']} cards, "
               f"engine={engine}, tau={res['reader']['tau']}")
    typer.echo(f"dose fields: silent errors {se['k']}/{se['n']} (95% CI {se['ci95'][0]:.3f}-{se['ci95'][1]:.3f}), "
               f"coverage {d['coverage']['point']:.3f}, exact {d['exact_match_accuracy']['point']}")
    u = d["unreadable_on_card"]
    typer.echo(f"dose fields the card marks unreadable: {u['fields']}, read anyway: {u['read_anyway']}")
    pl = m["plan_level_silent_error"]
    typer.echo(f"plans: {pl['n']} produced, {pl['k']} wrong; negatives given a plan: {m['negatives']['got_a_plan']}")
    typer.echo(f"results: {path}")
    if max_silent_upper is not None and se["ci95"][1] is not None and se["ci95"][1] > max_silent_upper:
        typer.echo(f"FAIL: silent-error upper bound {se['ci95'][1]:.4f} > {max_silent_upper}", err=True)
        raise typer.Exit(1)
    if min_coverage is not None and (d["coverage"]["point"] or 0.0) < min_coverage:
        typer.echo(f"FAIL: only {d['coverage']['k']} of {d['coverage']['n']} dose fields read, less than {min_coverage}", err=True)
        raise typer.Exit(1)


@app.command("eval-real")
def eval_real(dataset: Path = typer.Argument(..., exists=True, file_okay=False),
              images: Path = typer.Option(..., exists=True, file_okay=False),
              sealed: Path = typer.Option(...), seed: int = typer.Option(42),
              engine: str = typer.Option("rapidocr"), tau: Optional[float] = typer.Option(None)):
    """Blind prediction only. Give the printed seal digest to the study custodian."""
    from .eval.harness import predict_real

    typer.echo(predict_real(dataset, images, sealed, seed=seed, reader=engine, tau=tau))


@app.command("score-real")
def score_real(dataset: Path = typer.Argument(..., exists=True, file_okay=False),
               sealed: Path = typer.Option(..., exists=True, dir_okay=False),
               seal_sha256: str = typer.Option(...)):
    """Custodian step: verify a frozen prediction file and score independent references."""
    from .eval.harness import score_real as score

    typer.echo(json.dumps(score(dataset, sealed, seal_sha256), indent=2))


@app.command()
def bench(image: Path = typer.Option(..., exists=True, dir_okay=False),
          engine: Optional[str] = typer.Option(None), threads: Optional[int] = typer.Option(None),
          runs: int = typer.Option(300), warmup: int = typer.Option(30),
          out: Path = typer.Option(Path("bench/results"))):
    """Time the reader stages on one image (chakra-gi ADR-0009 protocol: p95 is the headline)."""
    import os

    if threads:
        os.environ["AGRIMATE_OCR_THREADS"] = str(threads)
    throttling = disable_power_throttling()
    from vendor.chakra_edge_core.bench import summarize_ms, time_fn, write_result

    from .reader.engines import get_engine
    from .reader.parse import parse_tokens
    from .reader.preprocess import decode, prepare
    from .reader.reader import read_card

    data = image.read_bytes()
    eng = get_engine(engine)
    prepared = prepare(decode(data))
    tokens = eng.tokens(prepared.image)
    stages = {
        "preprocess": lambda: prepare(decode(data)),
        "ocr": lambda: eng.tokens(prepared.image),
        "parse": lambda: parse_tokens(tokens),
        "end_to_end": lambda: read_card(data, engine=eng),
    }
    metrics = {}
    for name, fn in stages.items():
        typer.echo(f"timing {name}: {warmup} warm-up + {runs} runs", err=True)
        metrics[name] = summarize_ms(time_fn(fn, warmup=warmup, runs=runs))
    metrics["max_rss_mib"] = peak_rss_mib()
    path = write_result(out, f"reader-{eng.name}-t{threads or 'all'}", metrics, fingerprint=host_info(),
                        config={"engine": eng.name, "threads": threads or "all", "image": image.name,
                                "image_size": list(prepared.source_size), "models": eng.describe(),
                                "windows_power_throttling": throttling})
    for name in stages:
        m = metrics[name]
        typer.echo(f"{name:11s} p50 {m['p50_ms']:9.1f} ms   p95 {m['p95_ms']:9.1f} ms")
    typer.echo(f"max RSS {metrics['max_rss_mib']} MiB   results: {path}")


def disable_power_throttling() -> Optional[str]:
    """On Windows, opt this process out of execution-speed power throttling (EcoQoS).

    Windows 11 throttles processes it treats as background work, such as one started from a
    hidden window. On a hybrid CPU (performance + efficiency cores) that moved a 1-thread bench
    onto slow cores: OCR took 20 s per card instead of 8 s on the Aspire 7 (6 Dec 2026). A bench
    measures the machine, not the scheduler's background policy, so it opts out and says so in
    the results. Returns "off", "unchanged" if the call failed, or None off Windows.
    """
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class _State(ctypes.Structure):  # PROCESS_POWER_THROTTLING_STATE
        _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]

    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    # Version 1; ControlMask = PROCESS_POWER_THROTTLING_EXECUTION_SPEED; StateMask 0 = never throttle.
    state = _State(1, 1, 0)
    process_power_throttling = 4  # PROCESS_INFORMATION_CLASS.ProcessPowerThrottling
    ok = kernel32.SetProcessInformation(kernel32.GetCurrentProcess(), process_power_throttling,
                                        ctypes.byref(state), ctypes.sizeof(state))
    return "off" if ok else "unchanged"


def peak_rss_mib() -> float:
    """Peak resident memory of this process in MiB, on Linux, macOS and Windows.

    `resource` does not exist on Windows, where the peak working set is the equivalent figure.
    """
    import sys

    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class _Counters(ctypes.Structure):  # PROCESS_MEMORY_COUNTERS
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

        c = _Counters()
        c.cb = ctypes.sizeof(c)
        psapi, kernel32 = ctypes.WinDLL("psapi"), ctypes.WinDLL("kernel32")
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Counters), wintypes.DWORD]
        if not psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(c), c.cb):
            raise OSError("GetProcessMemoryInfo failed")
        return round(c.PeakWorkingSetSize / 1048576, 1)
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss  # KiB on Linux, bytes on macOS
    return round(peak / (1048576 if sys.platform == "darwin" else 1024), 1)


def host_info() -> dict:
    """The core's host fingerprint, with CPU name and RAM filled in on Windows (no /proc there)."""
    import sys

    from vendor.chakra_edge_core.bench import host_fingerprint

    fp = host_fingerprint()
    if sys.platform != "win32":
        return fp
    import ctypes
    import winreg
    from ctypes import wintypes

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
            fp["cpu_model"] = winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
    except OSError:
        pass

    class _MemStatus(ctypes.Structure):  # MEMORYSTATUSEX
        _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

    m = _MemStatus()
    m.dwLength = ctypes.sizeof(m)
    if ctypes.WinDLL("kernel32").GlobalMemoryStatusEx(ctypes.byref(m)):
        fp["ram_gib"] = round(m.ullTotalPhys / 1073741824, 2)
    import platform

    fp["kernel"] = platform.version()  # e.g. 10.0.26300; platform.release() only says "10" or "11"
    return fp


def main():  # console-script entry point
    app()


if __name__ == "__main__":
    sys.exit(main())
