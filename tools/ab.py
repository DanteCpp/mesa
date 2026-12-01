#!/usr/bin/env python3
"""Paired A/B runs of gpubench-vk on the M1 Max.

Each arm names a Vulkan ICD and, optionally, asahi module parameters to set
(dev-2 kernel switches under /sys/module/asahi/parameters) and extra
environment. Pairs alternate the arm order and rotate the case order. Every
process must report status ok and, where the workload has a checker, a valid
result. With --counter, the process's own successful DRM submissions are
counted and compared with the device-wide completed-job counter.

Writes one JSON line per process and prints a summary with the median of the
process medians, the change and the number of pairs in which the second arm
was faster.
"""
import argparse
import datetime
import gzip
import json
import os
import statistics
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

STATS = Path("/sys/class/drm/renderD128/device/agx_stats")
PARAMS = Path("/sys/module/asahi/parameters")


def snapshot():
    try:
        return {k: int(v) for k, v in (l.split() for l in STATS.read_text().splitlines())}
    except OSError:
        return {}


def set_params(values):
    for name, value in (values or {}).items():
        (PARAMS / name).write_text(str(value))


def read_params(names):
    out = {}
    for name in names:
        try:
            out[name] = (PARAMS / name).read_text().strip()
        except OSError:
            out[name] = None
    return out


def run_one(opts, scratch, arm_name, arm, case, pair):
    counters = scratch / "submit-counts.bin"
    counters.write_bytes(bytes(32))
    env = dict(os.environ)
    env.update(VK_DRIVER_FILES=str(Path(os.path.expandvars(arm["icd"])).resolve()),
               MESA_SHADER_CACHE_DIR=str(scratch / ("cache-" + arm_name)),
               HK_SYSMEM="53687091200")
    env.update(arm.get("env", {}))
    if opts.counter:
        preload = [p for p in (arm.get("env", {}).get("LD_PRELOAD", ""), str(opts.counter.resolve())) if p]
        env.update(LD_PRELOAD=":".join(preload), GB_OWN_GPU_COUNTERS=str(counters))
    set_params(arm.get("sysfs"))
    preexec = None
    if arm.get("memattr_self"):
        # The thread group keeps this PID across exec, so only the benchmark's
        # own bindings take the experimental attribute.
        def preexec():
            (PARAMS / "dev_memattr_tgid").write_text(str(os.getpid()))
    cmd = [str(opts.bench.resolve()), *case["args"], "--warmup-ms", "300", "--runs", "5",
           "--run-ms", "250", "--timed-runs", str(opts.timed_runs)]
    stamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
    time.sleep(opts.settle)
    before = snapshot()
    start = time.monotonic()
    proc = subprocess.run(cmd, env=env, text=True, capture_output=True, preexec_fn=preexec)
    duration = time.monotonic() - start
    after = snapshot()
    row = dict(case=case["name"], arm=arm_name, pair=pair + 1, utc=stamp, command=cmd,
               icd=arm["icd"], sysfs=read_params((arm.get("sysfs") or {}).keys()),
               duration_s=duration, before=before, after=after, returncode=proc.returncode)
    if proc.stderr:
        row["stderr"] = proc.stderr[-4000:]
    try:
        row["benchmark"] = json.loads(proc.stdout)
    except json.JSONDecodeError:
        row["stdout"] = proc.stdout[-4000:]
        row["invalid"] = "no JSON"
        return row
    if opts.counter:
        jobs, render, compute, errors = struct.unpack("=4Q", counters.read_bytes())
        row.update(own_submits=jobs, render_commands=render, compute_commands=compute,
                   counter_errors=errors)
        if "jobs" in after and "jobs" in before:
            row["extra_jobs"] = after["jobs"] - before["jobs"] - jobs
        if not jobs or errors:
            row["invalid"] = "submission counter"
    b = row["benchmark"]
    check = b.get("check")
    if b.get("status") != "ok":
        row["invalid"] = "status " + str(b.get("status"))
    elif isinstance(check, dict) and check.get("valid") is False:
        row["invalid"] = "check failed"
    return row


def metric(row, name):
    try:
        return row["benchmark"]["metrics"][name]["median"]
    except (KeyError, TypeError):
        return None


def summarize(rows, arms, cases, metric_names):
    a, b = arms
    lines = []
    for case in cases:
        for name in metric_names:
            va = [metric(r, name) for r in rows if r["case"] == case and r["arm"] == a and "invalid" not in r]
            vb = [metric(r, name) for r in rows if r["case"] == case and r["arm"] == b and "invalid" not in r]
            va = [v for v in va if v is not None]
            vb = [v for v in vb if v is not None]
            if not va or not vb:
                continue
            ma, mb = statistics.median(va), statistics.median(vb)
            faster = 0
            npairs = 0
            for p in sorted({r["pair"] for r in rows if r["case"] == case}):
                ra = [metric(r, name) for r in rows if r["case"] == case and r["pair"] == p and r["arm"] == a and "invalid" not in r]
                rb = [metric(r, name) for r in rows if r["case"] == case and r["pair"] == p and r["arm"] == b and "invalid" not in r]
                if ra and rb and ra[0] is not None and rb[0] is not None:
                    npairs += 1
                    faster += rb[0] < ra[0]
            lines.append(f"{case:28s} {name:16s} {a}={ma:10.2f} {b}={mb:10.2f} "
                         f"{100 * (mb - ma) / ma:+7.2f}%  {b} faster {faster}/{npairs}")
    invalid = [r for r in rows if "invalid" in r]
    lines.append(f"{len(rows)} processes, {len(invalid)} invalid")
    for r in invalid:
        lines.append(f"  invalid: {r['case']} {r['arm']} pair {r['pair']}: {r['invalid']}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bench", type=Path, required=True)
    ap.add_argument("--arms", type=Path, required=True, help="JSON object with exactly two arms")
    ap.add_argument("--cases", type=Path, required=True, help="JSON list of {name, args}")
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--scratch", type=Path, required=True)
    ap.add_argument("--counter", type=Path)
    ap.add_argument("--pairs", type=int, default=6)
    ap.add_argument("--timed-runs", type=int, default=3)
    ap.add_argument("--settle", type=float, default=0.3)
    ap.add_argument("--metrics", default="us_per_submit,gpu_us")
    args = ap.parse_args()
    arms = json.loads(args.arms.read_text())
    cases = json.loads(args.cases.read_text())
    names = list(arms)
    if len(names) != 2:
        sys.exit("need exactly two arms")
    rows = []
    args.scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=args.scratch) as tmp, gzip.open(args.output, "xt") as out:
        for pair in range(args.pairs):
            order = names if pair % 2 == 0 else names[::-1]
            offset = pair % len(cases)
            for case in cases[offset:] + cases[:offset]:
                for arm in order:
                    row = run_one(args, Path(tmp), arm, arms[arm], case, pair)
                    rows.append(row)
                    out.write(json.dumps(row, separators=(",", ":")) + "\n")
                    out.flush()
                    t = metric(row, "us_per_submit")
                    print(f"pair {pair + 1} {case['name']} {arm} "
                          f"{'%.2f us' % t if t is not None else '-'} {row.get('invalid', '')}", flush=True)
        # Restore the first arm's parameters so the machine is left as found.
        set_params(arms[names[0]].get("sysfs"))
    report = summarize(rows, names, [c["name"] for c in cases], args.metrics.split(","))
    print(report)
    args.output.with_suffix("").with_suffix(".summary.txt").write_text(report + "\n")


if __name__ == "__main__":
    main()
