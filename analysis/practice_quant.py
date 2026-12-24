"""Free practice for quant.py: go back to a past day, forecast K days ahead, score with the real price.

Settings are chosen on 2019-2023 and checked on 2024-2026. Same maths as quant.simulate (EWMA-standardised
bootstrap, no drift). Score = 50*ln(density at the real outcome), the scale of Metaculus peer points for
numeric questions; only differences between settings mean anything. Uses only data before each start day.
"""
import json, sys, time
from datetime import date
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.stdout.reconfigure(encoding="utf-8")
import quant

GROUPS = {
    "stock index": ["^GSPC", "^NDX", "^DJI", "^N225"], "stock": ["AAPL", "NVDA", "MSFT", "TSLA", "JPM", "XOM"],
    "commodity": ["GC=F", "SI=F", "CL=F", "BZ=F", "HG=F"], "fx": ["EURUSD=X", "JPY=X", "KRW=X"],
    "crypto": ["BTC-USD", "ETH-USD"], "vix": ["^VIX"], "yield/spread": ["fred:DGS10", "fred:DGS2", "fred:BAMLH0A0HYM2"],
}
CACHE = ROOT / "data" / "quant_practice_prices.json"
HORIZONS = (5, 10, 20, 45)  # calendar-ish: business days ahead
WS = (0.2, 0.35, 0.5, 0.6, 0.75, 0.9); MULTS = (0.0, 0.2, 0.3, 0.4, 0.5); LAMS = (0.94, 0.97)


def load():
    if CACHE.exists() and time.time() - CACHE.stat().st_mtime < 5 * 86400:
        return json.loads(CACHE.read_text())
    out = {}
    for g, ids in GROUPS.items():
        for i in ids:
            try:
                s = quant.fetch_fred(i[5:], date.today()) if i.startswith("fred:") else quant.fetch_yahoo(i, date.today(), years=9)
                m = s.dates >= np.datetime64("2017-01-01")
                out[i] = [g, [str(d) for d in s.dates[m]], s.close[m].tolist()]
            except Exception as e:
                print("skip", i, str(e)[:80])
            time.sleep(0.4)
    CACHE.write_text(json.dumps(out)); return out


def ewma(r, lam):
    v = np.empty(len(r) + 1); var = np.var(r[:60])
    for t in range(len(r)):
        v[t] = var; var = lam * var + (1 - lam) * r[t] ** 2
    v[-1] = var
    return np.sqrt(np.maximum(v, 1e-16))


def logdens(samples, x):
    """log density of x under a smoothed histogram; 1% wide tail so that nothing is minus infinity."""
    s = samples.std(-1, keepdims=True); h = 0.2 * s
    k = np.exp(-0.5 * ((x[..., None] - samples) / h) ** 2).mean(-1) / (h[..., 0] * 2.5066)
    w = 4 * s[..., 0]; wide = np.exp(-0.5 * (x / w) ** 2) / (w * 2.5066)
    return np.log(0.99 * k + 0.01 * wide)


def main():
    rng = np.random.default_rng(3); P = load(); rows = []; pits = []
    noise = rng.normal(size=(1, 600))
    for name, (g, ds, cl) in P.items():
        ds = np.array(ds, dtype="datetime64[D]"); cl = np.array(cl); diff = g == "yield/spread"
        x = cl if diff else np.log(cl); r = np.diff(x); vol = {l: ewma(r, l) for l in LAMS}
        lm = np.log(cl)
        for t in range(500, len(x) - 1, 7):  # t = index of last known close
            for H in HORIZONS:
                target = np.busday_offset(ds[t], H, roll="forward"); j = np.searchsorted(ds, target, side="right") - 1
                if target > ds[-1] or j <= t: continue
                real = np.array([x[j] - x[t]]); lo = max(0, t - 750)
                steps = {"busday": H, "actual": int((target - ds[t]).astype(int)) if g == "crypto" else H}
                for sm, K in steps.items():
                    if sm == "actual" and g != "crypto": continue
                    for l in LAMS:
                        z = r[lo:t] / vol[l][lo:t]; z = z - z.mean()
                        S = z[rng.integers(0, len(z), size=(600, K))].sum(1)
                        now, lr = vol[l][t], r[t - 250:t].std()
                        for w in WS:
                            sg = np.sqrt(w * now**2 + (1 - w) * lr**2)
                            for m in MULTS:
                                smp = S * sg * np.exp(m * noise[0])
                                rows.append((name, g, ds[t].astype("datetime64[Y]").astype(int) + 1970, H, sm, l, w, m,
                                             50 * logdens(smp[None], real)[0], (smp < real).mean()))
    np.save(ROOT / "data" / "quant_practice.npy", np.array(rows, dtype=[("n", "U20"), ("g", "U14"), ("y", int), ("H", int), ("s", "U8"),
            ("l", float), ("w", float), ("m", float), ("sc", float), ("pit", float)]))
    print("rows", len(rows))


if __name__ == "__main__":
    t0 = time.time(); main(); print(f"{time.time()-t0:.0f}s")
