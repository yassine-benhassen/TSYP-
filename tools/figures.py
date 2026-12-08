"""Figures from results/*.json -> results/figures/*.png (only for sections with data)."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

RESULTS = Path(__file__).resolve().parents[1] / "results"


def _load(name: str) -> dict | None:
    p = RESULTS / f"{name}.json"
    if not p.exists():
        return None
    d = json.loads(p.read_text(encoding="utf-8"))
    return None if "status" in d else d


def main() -> None:
    """Draw the figures that have data."""
    out = RESULTS / "figures"
    out.mkdir(parents=True, exist_ok=True)
    made = []
    det = _load("detection")
    if det and det.get("latency"):
        fig, ax = plt.subplots(figsize=(6, 3))
        names = list(det["latency"])
        ax.barh(names, [det["latency"][n]["median_s"] for n in names], color="#4a7ab5", label="median")
        ax.scatter([det["latency"][n]["p90_s"] for n in names], names, color="#c0392b", zorder=3, label="p90")
        ax.set_xlabel("seconds from onset")
        ax.legend()
        fig.tight_layout()
        fig.savefig(out / "latency.png", dpi=150)
        made.append("latency.png")
    sec = _load("security")
    if sec:
        rows = [r for r in sec["attacks"] if r["attack"] != "flood"]
        if rows:
            fig, ax = plt.subplots(figsize=(6, 3))
            ax.bar([r["attack"] for r in rows], [r["frames_sent"] for r in rows], color="#999", label="sent")
            ax.bar([r["attack"] for r in rows], [r["rejected_total"] for r in rows], color="#2e8b57",
                   label="rejected (ECU log)", width=0.5)
            ax.set_ylabel("frames")
            ax.legend()
            plt.setp(ax.get_xticklabels(), rotation=30, ha="right")
            fig.tight_layout()
            fig.savefig(out / "security.png", dpi=150)
            made.append("security.png")
    print("figures: " + (", ".join(made) if made else "none (no measured data yet)"))


if __name__ == "__main__":
    main()
