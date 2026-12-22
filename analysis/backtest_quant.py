"""Backtest the quant module on past resolved market questions vs the bot consensus.

For each past numeric question whose title looks like a market question:
  LLM (titles only; resolved questions' criteria are hidden from bot tokens) -> spec,
  simulate with data strictly before the question's open date, compare with the outcome.
Score: quantile (pinball) loss at the 25/50/75th percentiles in the question's scaled 0-1 space
(proper score, lower is better), and coverage. Bot consensus quartiles come from
data/numeric_mc_outcomes.txt.
"""
import asyncio, json, math, sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import dotenv  # noqa: E402

dotenv.load_dotenv(ROOT / ".env")
import numpy as np  # noqa: E402
import quant  # noqa: E402
from forecasting_tools import GeneralLlm  # noqa: E402

D = ROOT / "data"
SEASONS = ["spring-aib-2026", "summer-futureeval-2026", "fall-futureeval-2026"]
posts = {p["id"]: p for s in SEASONS for p in json.loads((D / f"{s}.json").read_text(encoding="utf-8"))}
bots = {}
for tok in (D / "numeric_mc_outcomes.txt").read_text(encoding="utf-8").split("##MC##")[0].split():
    pid, res, qs = tok.split("|")
    bots[int(pid)] = (res, list(map(float, qs.split(","))))


def loc(x, sc):
    lo, hi, z = sc["range_min"], sc["range_max"], sc.get("zero_point")
    if z is None:
        return (x - lo) / (hi - lo)
    r = (hi - z) / (lo - z)
    v = (x - lo) * (r - 1) / (hi - lo) + 1
    return math.log(v) / math.log(r) if v > 0 else -1.0


def pinball(qs, y, levels=(0.25, 0.5, 0.75)):
    return sum((tau - (y < q)) * (y - q) for q, tau in zip(qs, levels)) / len(levels)


CACHE = D / "quant_specs.json"
specs = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}


async def main():
    llm = GeneralLlm("openrouter/anthropic/claude-sonnet-5.6", temperature=0, timeout=120, allowed_tries=2)
    cands = [p for pid, p in posts.items() if pid in bots and p["question"]["type"] in ("numeric", "discrete")
             and bots[pid][0] != "annulled" and quant.MARKET_HINT.search(p["title"])]
    print(f"candidates: {len(cands)}")
    rows = []
    for p in sorted(cands, key=lambda p: p["id"]):
        pid = p["id"]
        q = p["question"]
        as_of = date.fromisoformat((q.get("open_time") or p.get("open_time"))[:10])
        key = str(pid)
        if key not in specs:
            try:
                out = await llm.invoke(quant.SPEC_PROMPT.format(today=as_of.isoformat(), title=p["title"],
                                                                criteria="(not available)", fine_print="(not available)",
                                                                unit=q.get("unit") or "(none)"))
                specs[key] = quant.parse_json(out)
            except Exception as e:
                specs[key] = {"applicable": False, "reason": f"llm error {e}"}
            CACHE.write_text(json.dumps(specs, indent=1), encoding="utf-8")
        spec = specs[key]
        try:
            spec = quant.validate_spec(dict(spec))
            r = quant.simulate(spec, as_of)
        except Exception as e:
            print(f"  skip {pid}: {str(e)[:90]}  | {p['title'][:60]}")
            continue
        res, (bq1, bmed, bq3) = bots[pid]
        sc = q["scaling"]
        y = -0.01 if res == "below_lower_bound" else 1.01 if res == "above_upper_bound" else loc(float(res), sc)
        qq = [min(max(loc(r.percentiles[k], sc), 0.0), 1.0) for k in (25, 50, 75)]
        bb = [bq1, bmed, bq3]
        mix = [(a + b) / 2 for a, b in zip(qq, bb)]
        rows.append(dict(pid=pid, title=p["title"], y=y, quant=pinball(qq, y), bots=pinball(bb, y), mix=pinball(mix, y),
                         qin=qq[0] <= y <= qq[2], bin=bb[0] <= y <= bb[2], id=spec["series"]["id"], stat=spec["statistic"]))
        print(f"  {pid} {spec['series']['id']:>13s} {spec['statistic']:11s} y={y:5.2f} quant={qq[0]:.2f}/{qq[1]:.2f}/{qq[2]:.2f} bots={bq1:.2f}/{bmed:.2f}/{bq3:.2f}  loss q={rows[-1]['quant']:.3f} b={rows[-1]['bots']:.3f}")
    n = len(rows)
    print(f"\n=== {n} questions simulated ===")
    for k in ("quant", "bots", "mix"):
        print(f"  mean quantile loss {k:5s}: {np.mean([r[k] for r in rows]):.4f}")
    print(f"  quant better on {sum(r['quant'] < r['bots'] for r in rows)}/{n}")
    print(f"  inside middle-50%: quant {np.mean([r['qin'] for r in rows]):.0%}  bots {np.mean([r['bin'] for r in rows]):.0%}")
    by = {}
    for r in rows:
        by.setdefault(r["stat"], []).append(r)
    for k, rs in by.items():
        print(f"   {k:11s} n={len(rs):2d} quant {np.mean([r['quant'] for r in rs]):.4f} bots {np.mean([r['bots'] for r in rs]):.4f} mix {np.mean([r['mix'] for r in rs]):.4f}")
    (D / "quant_backtest.json").write_text(json.dumps(rows, indent=1, default=float), encoding="utf-8")


asyncio.run(main())
