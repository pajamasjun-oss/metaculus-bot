"""Is the simulated YES probability right? Past days, thresholds around the price, 'above on day D' and 'touches by day D'."""
import json, sys, time
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT)]; sys.stdout.reconfigure(encoding="utf-8")
import quant
P = json.loads((ROOT / "data" / "quant_practice_prices.json").read_text())
SER = {k: quant.Series(k, np.array(v[1], dtype="datetime64[D]"), *(np.array(v[2]),) * 3) for k, v in P.items()}
quant.fetch = lambda src, as_of: SER[src["id"]]
part = int(sys.argv[1]); names = sorted(SER)[part::3]; rng = np.random.default_rng(part); rows = []
for n in names:
    s = SER[n]; diff = n.startswith("fred:")
    for t in range(760, len(s.close) - 1, 25):
        for H in (5, 10, 20):
            end = np.busday_offset(s.dates[t], H, roll="forward"); j = np.searchsorted(s.dates, end, side="right") - 1
            if end > s.dates[-1] or j <= t: continue
            sd = np.std(np.diff(s.close[t - 250:t + 1]) if diff else np.diff(np.log(s.close[t - 250:t + 1]))) * H**.5
            for stat in ("level_at", "max"):
                k = rng.uniform(-1.6, 1.6) if stat == "level_at" else rng.uniform(.1, 2.2)
                y = s.close[t] + k * sd if diff else s.close[t] * np.exp(k * sd)
                r = quant.simulate({"series": {"source": "x", "id": n}, "statistic": stat, "dynamics": "diff" if diff else "log",
                                    "end": str(end)}, s.dates[t].item() + __import__("datetime").timedelta(days=1), n=1000)
                real = s.close[j] if stat == "level_at" else s.close[t + 1:j + 1].max()
                rows.append((stat == "max", quant.prob_yes(r.samples, ">", y), real > y))
np.save(ROOT / "data" / f"quant_binary_{part}.npy", np.array(rows, dtype=float))
