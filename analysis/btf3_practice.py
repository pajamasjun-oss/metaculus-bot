"""Free practice on BTF-3 (futuresearch-ai/BTF-3, CC-BY-NC-4.0; data stays in data/, not committed).

Tests post-processing RULES (extremize, clamp, shift, numeric widening) on another system's
forecasts. It says nothing about how good OUR bot is. Scores are 100*ln(p), so differences are
on the same scale as Metaculus peer-score points. Needs pandas+pyarrow (not in the bot's .venv).
Each rule is chosen on a random half and checked on the other half, 5,000 times.
"""
import sys
import numpy as np, pandas as pd

sys.stdout.reconfigure(encoding="utf-8")
rng = np.random.default_rng(1)
D = "data/btf3/btf3_{}_questions_and_forecasts.parquet"
sig = lambda z: 1 / (1 + np.exp(-z))
lgt = lambda p: np.log(p / (1 - p))


def table(name, labels, S, base):
    """S: questions x settings. Gain vs base with 95% CI, and out-of-half gain of the picked setting."""
    n = len(S); G = S - S[:, [base]]
    print(f"\n[{name}] n={n}  base={labels[base]}  base score={S[:, base].mean():.2f}")
    for j, l in enumerate(labels):
        se = G[:, j].std() / n**.5
        print(f"   {l:>22}: gain {G[:, j].mean():+6.2f}  (95% {G[:, j].mean()-1.96*se:+.2f} .. {G[:, j].mean()+1.96*se:+.2f})")
    picks, out = [], []
    for _ in range(5000):
        idx = rng.permutation(n); a, b = idx[: n // 2], idx[n // 2:]
        j = G[a].mean(0).argmax(); picks.append(j); out.append(G[b, j].mean())
    v, c = np.unique(picks, return_counts=True); o = np.argsort(-c)[:4]
    print("   picked most often:", ", ".join(f"{labels[v[i]]} {c[i]/50:.0f}%" for i in o),
          f"| gain on unseen half {np.mean(out):+.2f} (positive in {np.mean(np.array(out) > 0):.0%})")


b = pd.read_parquet(D.format("binary")).dropna(subset=["sota_forecast_probability"])
p = b.sota_forecast_probability.to_numpy() / 100; y = b.resolution.to_numpy()
ls = lambda q: 100 * np.log(np.where(y == 1, q, 1 - q))
c0 = lambda q, lo=.01: np.clip(q, lo, 1 - lo)
z = lgt(np.clip(p, 1e-3, 1 - 1e-3))
ks = [.7, .8, .9, 1, 1.05, 1.1, 1.15, 1.2, 1.3, 1.4, 1.5]
table("binary: push away from 50% (k)", [f"k={k}" for k in ks], np.c_[tuple(ls(c0(sig(k * z))) for k in ks)], 3)
cl = [.005, .01, .02, .03, .04, .05, .07]
table("binary: limits", [f"{c:.1%}..{1-c:.1%}" for c in cl], np.c_[tuple(ls(c0(p, c)) for c in cl)], 1)
sh = [-.4, -.3, -.2, -.1, 0, .1, .2, .3, .4]
table("binary: shift toward No(-)/Yes(+)", [f"shift={s:+}" for s in sh], np.c_[tuple(ls(c0(sig(z + s))) for s in sh)], 4)
print("\n calibration (said -> happened)")
g = pd.cut(p, [-.01, .03, .07, .15, .25, .4, .6, .75, .9, .97, 1])
for k, i in pd.Series(range(len(p))).groupby(g, observed=True):
    i = i.to_numpy(); print(f"   {str(k):>14} n={len(i):4d} said {p[i].mean():.1%} happened {y[i].mean():.1%}")

m = pd.read_parquet(D.format("numeric")).dropna(subset=["sota_forecast_cdf_1"])
C = m[[f"sota_forecast_cdf_{i}" for i in range(1, 6)]].to_numpy() / 100
X = m[[f"cutpoint_{i}" for i in range(1, 6)]].to_numpy(); r = m.resolution.to_numpy()
C = np.clip(np.maximum.accumulate(C, 1), .002, .998); bin_ = (r[:, None] >= X).sum(1)


def ns(cdf, u=0.0):
    pr = np.diff(np.c_[np.zeros(len(cdf)), cdf, np.ones(len(cdf))], axis=1).clip(1e-3)
    pr = pr / pr.sum(1, keepdims=True); pr = (1 - u) * pr + u / 6
    return 100 * np.log(pr[np.arange(len(pr)), bin_])


ws = [.6, .7, .8, .85, .9, 1, 1.1, 1.2, 1.4]
table("numeric: width (s<1 wider, s>1 narrower)", [f"s={s}" for s in ws], np.c_[tuple(ns(sig(s * lgt(C))) for s in ws)], 5)
us = [0, .02, .05, .08, .1, .15, .2, .3]
table("numeric: mix in a flat spread", [f"flat={u:.0%}" for u in us], np.c_[tuple(ns(C, u) for u in us)], 0)
pr = np.diff(np.c_[np.zeros(len(C)), C, np.ones(len(C))], axis=1)
print("\n numeric: share said vs happened per bin", np.round(pr.mean(0), 3), np.round(np.bincount(bin_, minlength=6) / len(r), 3))
