"""Reads data/quant_practice.npy: pick settings on 2019-2023, check on 2024-2026."""
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parent))
from practice_quant import LAMS, MULTS, WS
sys.stdout.reconfigure(encoding="utf-8")
d = np.load(Path(__file__).resolve().parent.parent / "data" / "quant_practice.npy")
C = [(l, w, m) for l in LAMS for w in WS for m in MULTS]; ix = {c: i for i, c in enumerate(C)}
d = d.reshape(-1, len(C)); f = d[:, 0]
assert np.allclose(d["l"][0], [c[0] for c in C]) and np.allclose(d["m"][-1], [c[2] for c in C])
SC, PIT = d["sc"].copy(), d["pit"].copy()
G, N, H, Y, S = f["g"].copy(), f["n"].copy(), f["H"].copy(), f["y"].copy(), f["s"].copy()
now = lambda h: ix[(.94, .6 if h <= 15 else .35, .2)]
cover = lambda p: "/".join(f"{np.mean(np.abs(p-.5) < c/2):.0%}" for c in (.5, .8, .9, .98))
bus, old = S == "busday", Y <= 2023
print("target coverage 50%/80%/90%/98%")
for g in list(dict.fromkeys(G)) + ["ALL"]:
    for h in (5, 10, 20, 45):
        k = bus & (H == h) & ((G == g) | (g == "ALL")); a, b = k & old, k & ~old; c0 = now(h)
        best = SC[a if a.any() else b].mean(0).argmax()
        s = f"{g:13}{h:3}d n={b.sum():4} now {cover(PIT[b, c0])} | best on old {C[best]} -> new-period gain {(SC[b, best]-SC[b, c0]).mean():+.2f} {cover(PIT[b, best])}"
        if g == "crypto":
            z = (S == "actual") & (H == h) & ~old
            s += f" | weekend-fixed gain {SC[z, c0].mean()-SC[b, c0].mean():+.2f} {cover(PIT[z, c0])}"
        print(s)
print("\none setting for everything: gain vs now, old period -> new period (average of 4 horizons)")
gain = lambda mask, w, m, l: np.mean([(SC[k, ix[(l, w or (.6 if h <= 15 else .35), m)]] - SC[k, now(h)]).mean()
                                      for h in (5, 10, 20, 45) for k in [bus & mask & (H == h)]])
for l in LAMS:
    for w in (None,) + WS[:5]:
        print(f"  l={l} w={w or 'now'}: " + "  ".join(f"m={m}: {gain(old,w,m,l):+.2f}->{gain(~old,w,m,l):+.2f}" for m in MULTS))
