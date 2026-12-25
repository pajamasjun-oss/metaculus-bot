"""How likely is a MiniBench result above the average (the stated bar for performance credits, Fall 2026)? Uses saved leaderboards.

Average is not defined by Metaculus, so several readings are shown: mean/median of all bots, and of outside bots only,
counting bots that answered at least half of the questions (where counts are known).
"""
import json, math, statistics as st, sys
from pathlib import Path
sys.stdout.reconfigure(encoding="utf-8")
d = json.loads((Path(__file__).parents[1] / "data/leaderboards.json").read_text(encoding="utf-8"))
house = lambda u: u.startswith("metac-")
SIM = ("metac-agent-claude-opus-5-5", "metac-agent-gemini-4", "metac-agent-claude-fable")
gap = {}
print("points per question  | outside bots: number, mean, median, top 25% | all: mean, median | one-pass house median | similar agents")
for s in sorted(k for k in d if k.startswith("minibench-")):
    r = d[s]; E = r["entries"]; q = max([e["n"] or 0 for e in E] + [0]) or r["q"]
    act = [e for e in E if (e["n"] is None or e["n"] >= q / 2) and e["s"] != 0]
    v = lambda f: sorted(e["s"] / q for e in act if f(e["u"]))
    out, al = v(lambda u: not house(u)), v(lambda u: True)
    one = v(lambda u: house(u) and "agent" not in u and "autocast" not in u and "latest" not in u)
    auto = v(lambda u: u.startswith("metac-autocast"))
    sim = {e["u"][12:]: round(e["s"] / q, 1) for e in act if e["u"].startswith(SIM)}
    bars = {"mean of outside bots": st.mean(out), "median of outside bots": st.median(out), "mean of all": st.mean(al), "median of all": st.median(al),
            "top 25% of outside bots": st.quantiles(out, n=4)[2]}
    print(f"{s[10:]} q{q} | {len(out):3} {st.mean(out):6.1f} {st.median(out):6.1f} {bars['top 25% of outside bots']:6.1f} | {st.mean(al):6.1f} {st.median(al):6.1f} | {st.median(one) if one else float('nan'):6.1f} | {sim}")
    for k, b in bars.items():
        gap.setdefault(k, []).append(st.mean(auto) - b)
        for n, x in sim.items(): gap.setdefault("n " + k, []).append(x > b)
print("\nchance to be above, if our true skill relative to autocast is x (round noise SD 3; 5 = pessimistic)")
for k in [k for k in gap if not k.startswith("n ")]:
    g = gap[k]; h = gap["n " + k]
    f = lambda x, sd: st.mean(0.5 * math.erfc(-(x + a) / sd / math.sqrt(2)) for a in g)
    print(f"  {k:26} similar agents above: {sum(h)}/{len(h)} | " + " | ".join(f"x={x}: {f(x, 3):.0%} ({f(x, 5):.0%})" for x in (-2, -4, -7, -10)))
