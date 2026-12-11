"""Benchmark the CV module on recorded scenarios: detection, latency, false alarms.

    python tools/benchmark.py recordings
    python tools/benchmark.py recordings --labels recordings/labels.csv --out results

Labels (either way, the CSV wins when both exist):
  * <video>.label.json written by tools/record.py (--label + the 'm' key), or
  * a CSV with columns  file,class,onset_s,end_s   e.g.
        file,class,onset_s,end_s
        normal_01.mp4,normal,,
        stroke_droop_left_01.mp4,stroke,24.5,
        hypo_eyes_01.mp4,alertness,20.0,
    class: normal | alertness (= hypoglycemia) | stroke. onset_s: seconds from
    the start of the video when the symptom starts.

By default every recording calibrates on its own first seconds (look straight
~6 s, then close the eyes ~3 s), exactly like a real start-up. Use --baseline to
use a saved calibration file instead.

Writes <out>/benchmark.md (tables for the paper), <out>/benchmark_videos.csv and,
with --save-jsonl, the full CV output of every recording. Replays use the
recorded timestamps, so results are identical on every run (reproducible).
"""
from __future__ import annotations

import argparse
import csv
import json
import platform
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dms.calibration import Baseline  # noqa: E402
from dms.camera import VideoSource  # noqa: E402
from dms.config import load_config  # noqa: E402
from dms.evaluation import GROUPS, score_video, summarize  # noqa: E402
from dms.pipeline import DriverMonitor  # noqa: E402

VIDEO_EXT = {".mp4", ".avi", ".mkv", ".mov"}


def load_labels(folder: Path, csv_path: Path | None) -> dict:
    labels = {}
    for js in folder.glob("*.label.json"):
        d = json.loads(js.read_text(encoding="utf-8"))
        labels[js.name[: -len(".label.json")]] = d
    if csv_path and csv_path.exists():
        with open(csv_path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                num = lambda k: float(r[k]) if r.get(k) not in (None, "") else None  # noqa: E731
                labels[Path(r["file"]).stem] = {"class": r["class"].strip(), "onset_s": num("onset_s"),
                                                "end_s": num("end_s")}
    return labels


def run_video(cfg, path: Path, baseline, hands, jsonl):
    mon = DriverMonitor(cfg, baseline, hands=hands)
    mon.on_calibrated = lambda b: None
    src = VideoSource(path, realtime=False)
    series = {g: [] for g in GROUPS}
    eval_start, t_end, proc, n = None, 0.0, [], 0
    try:
        while True:
            frame, t = src.read()
            if frame is None:
                break
            st = mon.process(frame, t)
            n += 1
            t_end = t
            proc.append(st["proc_ms"])
            if jsonl:
                jsonl.write(json.dumps(st, separators=(",", ":")) + "\n")
            if "calibrating" in st or "learning" in st:
                continue
            if eval_start is None:
                eval_start = t
            for g in GROUPS:
                series[g].append((t, st[g]["level"], st[g]["confidence"]))
    finally:
        src.close()
        mon.close()
    return series, eval_start, t_end, proc, n


def fmt(v, spec=".1f", none="-"):
    return none if v is None else format(v, spec)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", help="folder with the recordings (.mp4 + .csv timestamps)")
    ap.add_argument("--labels", help="labels CSV (default: <folder>/labels.csv)")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--baseline", help="use this calibration file instead of calibrating on each video")
    ap.add_argument("--no-hands", action="store_true")
    ap.add_argument("--adapt", action="store_true",
                    help="learn each driver for adaptation.learn_s first (recordings must be longer than that)")
    ap.add_argument("--max-delay", type=float, default=30.0, help="detections later than this after onset are missed")
    ap.add_argument("--out", default="results")
    ap.add_argument("--save-jsonl", action="store_true", help="also save the CV output of every recording")
    args = ap.parse_args()

    cfg = load_config(args.config)
    cfg["display"]["enabled"] = False
    cfg["adaptation"]["enabled"] = bool(args.adapt)
    folder = Path(args.folder)
    labels = load_labels(folder, Path(args.labels) if args.labels else folder / "labels.csv")
    videos = sorted(p for p in folder.iterdir() if p.suffix.lower() in VIDEO_EXT)
    baseline = Baseline.load(args.baseline) if args.baseline else None
    if args.baseline and baseline is None:
        sys.exit(f"calibration file not found: {args.baseline}")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    hands = False if args.no_hands else None

    scores, all_proc, frames, data_s = [], [], 0, 0.0
    for v in videos:
        lab = labels.get(v.stem)
        if lab is None:
            print(f"[skip] {v.name}: no label")
            continue
        print(f"[run ] {v.name} ({lab['class']}, onset {lab.get('onset_s')})", flush=True)
        jsonl = open(out / f"{v.stem}.jsonl", "w", encoding="utf-8") if args.save_jsonl else None
        try:
            series, eval_start, t_end, proc, n = run_video(cfg, v, baseline, hands, jsonl)
        finally:
            if jsonl:
                jsonl.close()
        all_proc += proc
        frames += n
        data_s += t_end
        sc = score_video(v.name, lab["class"], lab.get("onset_s"), lab.get("end_s"), eval_start, t_end,
                         series, args.max_delay)
        scores.append(sc)
        res = sc.note or (f"latency {fmt(sc.latency_s)} s" if sc.detected else
                          ("MISSED" if sc.detected is False else "normal"))
        print(f"       -> {res}; false alarms {len(sc.false_alarms)}; wrong group {len(sc.wrong_group)}")

    if not scores:
        sys.exit("no labelled recordings found")
    summ = summarize(scores)

    with open(out / "benchmark_videos.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["file", "class", "onset_s", "calibrated_at_s", "duration_s", "normal_s", "detected",
                    "latency_s", "confidence", "false_alarms", "wrong_group", "note"])
        for s in scores:
            w.writerow([s.name, s.cls, s.onset_s, fmt(s.eval_start, ".2f", ""), f"{s.duration_s:.2f}",
                        f"{s.normal_s:.1f}", s.detected, s.latency_s, s.conf_at_alert,
                        ";".join(f"{g}@{t}" for t, g in s.false_alarms),
                        ";".join(f"{g}@{t}" for t, g in s.wrong_group), s.note])

    p = np.array(all_proc) if all_proc else np.zeros(1)
    lines = [
        f"# CV module benchmark ({datetime.now():%Y-%m-%d %H:%M})",
        "",
        f"Machine: {platform.system()} {platform.machine()}, "
        f"Python {platform.python_version()}. Config: `{args.config}`. "
        f"Calibration: {'file ' + args.baseline if args.baseline else 'on the start of each recording'}. "
        f"Hands: {'off' if args.no_hands else 'on'}.",
        "",
        f"Recordings: {summ['videos']} ({summ['scored']} scored). "
        f"Latency = alert time - labelled symptom onset. Missed = no alert within {args.max_delay:.0f} s.",
        "",
        "## Detection",
        "",
        "| Class | Recordings | Detected | Sensitivity | Latency median (s) | Latency p90 (s) | Latency max (s) "
        "| Mean confidence | Wrong-group alerts |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for cls, c in summ["classes"].items():
        lines.append(f"| {cls} | {c['n']} | {c['detected']} | {fmt(c['sensitivity'], '.0%')} | "
                     f"{fmt(c['latency_median_s'])} | {fmt(c['latency_p90_s'])} | {fmt(c['latency_max_s'])} | "
                     f"{fmt(c['conf_mean'], '.2f')} | {c['wrong_group_alerts']} |")
    lines += [
        "",
        "## False alarms (normal driving)",
        "",
        f"Normal driving evaluated: {summ['normal_hours'] * 60:.1f} min. "
        f"False alarms: {summ['false_alarms']} "
        f"({fmt(summ['false_alarms_per_hour'], '.1f')} per hour).",
        "",
        "## Processing speed",
        "",
        f"Frames: {frames}. CV processing time per frame: mean {p.mean():.1f} ms, "
        f"p95 {np.percentile(p, 95):.1f} ms, max {p.max():.1f} ms "
        f"(max sustainable rate about {1000 / max(p.mean(), 1e-6):.1f} fps). "
        f"Recorded data rate: {frames / max(data_s, 1e-6):.1f} fps.",
        "",
        "## Per recording",
        "",
        "| File | Class | Onset (s) | Result | Latency (s) | False alarms | Note |",
        "|---|---|---|---|---|---|---|",
    ]
    for s in scores:
        res = "-" if s.note else ("detected" if s.detected else ("missed" if s.detected is False else "normal"))
        lines.append(f"| {s.name} | {s.cls} | {fmt(s.onset_s)} | {res} | {fmt(s.latency_s)} | "
                     f"{len(s.false_alarms)} | {s.note} |")
    md = "\n".join(lines) + "\n"
    (out / "benchmark.md").write_text(md, encoding="utf-8")
    (out / "benchmark.json").write_text(json.dumps(summ, indent=1), encoding="utf-8")
    print("\n" + md)
    print(f"saved {out / 'benchmark.md'}, {out / 'benchmark_videos.csv'}, {out / 'benchmark.json'}")


if __name__ == "__main__":
    t0 = time.time()
    main()
    print(f"done in {time.time() - t0:.0f} s")
