"""Runs the real quant.simulate on past days: crypto weekend fix, and VIX mean reversion (pick 2020-23, check 2024-26)."""
import json, sys, time
from datetime import timedelta
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]; sys.stdout.reconfigure(encoding="utf-8")
import quant
from practice_quant import logdens
P = json.loads((ROOT / "data" / "quant_practice_prices.json").read_text())
SER = {k: quant.Series(k, np.array(v[1], dtype="datetime64[D]"), *(np.array(v[2]),) * 3) for k, v in P.items()}
quant.fetch = lambda src, as_of: SER[src["id"]]
cover = lambda p: "/".join(f"{np.mean(np.abs(p-.5) < c/2):.0%}" for c in (.5, .8, .9, .98))


def run(name, H, every=10):
    s = SER[name]; out = []
    for t in range(760, len(s.close) - 1, every):
        as_of = (s.dates[t] + 1).item(); end = np.busday_offset(s.dates[t], H, roll="forward")
        j = np.searchsorted(s.dates, end, side="right") - 1
        if end > s.dates[-1] or j <= t: continue
        res = quant.simulate({"series": {"source": "yahoo", "id": name}, "statistic": "level_at", "dynamics": "log",
                              "end": str(end)}, as_of, n=1200)
        smp = np.log(res.samples); x = np.log(s.close[j])
        out.append((as_of.year, 50 * logdens(smp[None], np.array([x]))[0], (smp < x).mean()))
    return np.array(out)


t0 = time.time(); fixed = quant.trading_days
if "crypto" in sys.argv:
    for H in (5, 10, 20, 45):
        a = np.vstack([run(n, H) for n in ("BTC-USD", "ETH-USD")])
        quant.trading_days = lambda d, x, y: quant.business_days(x, y); b = np.vstack([run(n, H) for n in ("BTC-USD", "ETH-USD")]); quant.trading_days = fixed
        for nm, k in (("2020-23", a[:, 0] <= 2023), ("2024-26", a[:, 0] > 2023)):
            g = a[k, 1] - b[k, 1]
            print(f"crypto {H:2}d {nm} n={k.sum()} before {cover(b[k,2])} after {cover(a[k,2])} gain {g.mean():+.2f}")
if "vix" in sys.argv:
    for H in (5, 10, 20, 45):
        base = None
        for th in (0.0, .01, .02, .03, .05, .08):
            quant.MEAN_REVERSION["^VIX"] = th; a = run("^VIX", H, 5); base = a if base is None else base
            o = a[:, 0] <= 2023; print(f"vix {H:2}d pull={th:.2f} old {np.mean(a[o,1]-base[o,1]):+.2f} new {np.mean(a[~o,1]-base[~o,1]):+.2f} (n={o.sum()}/{(~o).sum()}) covers new {cover(a[~o,2])}")
print(f"{time.time()-t0:.0f}s")
