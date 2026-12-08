"""Exact confidence intervals for trial counts and event rates.

    python -m tools.ci_binomial 9 10          # 9 successes in 10 trials
    python -m tools.ci_binomial --rate 1 2.5  # 1 event in 2.5 hours
"""

from __future__ import annotations

import argparse

from scipy.stats import beta, chi2


def clopper_pearson(k: int, n: int, conf: float = 0.95) -> tuple[float, float]:
    """Exact (Clopper-Pearson) interval for a binomial proportion k/n."""
    if n <= 0:
        raise ValueError("n must be positive")
    if not 0 <= k <= n:
        raise ValueError("need 0 <= k <= n")
    a = 1.0 - conf
    lo = 0.0 if k == 0 else float(beta.ppf(a / 2, k, n - k + 1))
    hi = 1.0 if k == n else float(beta.ppf(1 - a / 2, k + 1, n - k))
    return lo, hi


def poisson_rate(k: int, exposure: float, conf: float = 0.95) -> tuple[float, float, float]:
    """Exact (Garwood) interval for an event rate: k events over `exposure` (e.g. hours)."""
    if exposure <= 0:
        raise ValueError("exposure must be positive")
    a = 1.0 - conf
    lo = 0.0 if k == 0 else float(chi2.ppf(a / 2, 2 * k)) / 2
    hi = float(chi2.ppf(1 - a / 2, 2 * k + 2)) / 2
    return k / exposure, lo / exposure, hi / exposure


def main() -> None:
    """Print an interval."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("k", type=int)
    ap.add_argument("n", type=float, help="trials, or exposure with --rate")
    ap.add_argument("--rate", action="store_true")
    ap.add_argument("--conf", type=float, default=0.95)
    args = ap.parse_args()
    if args.rate:
        r, lo, hi = poisson_rate(args.k, args.n, args.conf)
        print(f"{args.k} events / {args.n:g} = {r:.4g} per unit, {args.conf:.0%} CI [{lo:.4g}, {hi:.4g}]")
    else:
        lo, hi = clopper_pearson(args.k, int(args.n), args.conf)
        print(f"{args.k}/{int(args.n)} = {args.k / args.n:.3f}, {args.conf:.0%} CI [{lo:.3f}, {hi:.3f}]")


if __name__ == "__main__":
    main()
