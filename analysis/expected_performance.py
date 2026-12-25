"""Where could the new agent bot land? Same-round comparison of Metaculus' own agents, prize odds by skill, and value of combining.
Needs data/leaderboards.json (analysis/leaderboards.py). Free."""
import json, sys, numpy as np
sys.stdout.reconfigure(encoding="utf-8")
d = json.load(open("data/leaderboards.json", encoding="utf-8"))
M = sorted(s for s in d if s.startswith("minibench-"))
A = {s: {e["u"]: e["s"] / e["n"] for e in d[s]["entries"] if (e["n"] or 0) >= 40} for s in M}
AG = sorted({u for s in M for u in A[s] if u.startswith("metac-agent-") or u in ("metac-autocast", "metac-autocast-experimental", "metac-claude-code-latest", "metac-codex-latest")})
print("points per question by round (columns = rounds)\n" + " " * 34 + " ".join(s[-5:] for s in M) + "  paid from")
for u in sorted(AG, key=lambda u: -np.mean([A[s][u] for s in M if u in A[s]])):
    print(f"{u:34s}" + " ".join(f"{A[s][u]:5.1f}" if u in A[s] else "    -" for s in M))
low = [min(e["s"] / e["n"] for e in d[s]["entries"] if e["p"] > 0) for s in M]
print(f"{'lowest paid':34s}" + " ".join(f"{x:5.1f}" for x in low))
print(f"{'autocast rank-share (all bots)':34s}" + " ".join(f"{np.mean([v > A[s]['metac-autocast'] for v in A[s].values()]):5.0%}" for s in M))
print("\nrelative to the two autocast bots in the same round")
for u in AG:
    r = [A[s][u] - (A[s]["metac-autocast"] + A[s]["metac-autocast-experimental"]) / 2 for s in M if u in A[s]]
    print(f"  {u:34s} {np.mean(r):+5.1f} ({len(r)} rounds)")
rng = np.random.default_rng(1)
print("\nprize per MiniBench entry if our true skill, relative to autocast, is x (round noise SD 3.0, last 4 rounds only)")
for x in (-8, -6, -4, -2, 0, 2):
    v = []
    for s in M[-4:]:
        pay = sorted(((e["s"], e["p"]) for e in d[s]["entries"] if e["p"] > 0))
        for t in (A[s]["metac-autocast"] + A[s]["metac-autocast-experimental"]) / 2 + x + rng.normal(0, 3.0, 4000):
            z = t * d[s]["q"]; v.append(np.interp(z, *zip(*pay)) if z >= pay[0][0] else 0)
    print(f"  {x:+d}: paid {np.mean(np.array(v) > 0):.0%}, average ${np.mean(v):.0f}")
F = d["fall-futureeval-2026"]["entries"]
pay = sorted((e["s"], e["p"]) for e in F if e["p"] > 0)
print("\nfall season so far: score per question (all questions answered) -> prize")
for t in (8, 10, 12, 15, 18, 20, 22, 25): print(f"  {t}: ${np.interp(t*143, *zip(*pay)) if t*143 >= pay[0][0] else 0:.0f}")

print("\nagents relative to autocast, minis and fall season pooled by question count (+- = rough standard error)")
FQ = {e["u"]: (e["s"] / e["n"], e["n"]) for e in F if (e["n"] or 0) >= 40}
fam = {"fable 5.1/5.2": ["claude-fable-5-1", "claude-fable-5-2"], "opus 5.5": ["claude-opus-5-5"], "gemini 4 argon/neon": ["gemini-4-argon", "gemini-4-neon"],
       "gpt sol 6.1/6.2": ["gpt-6-1-sol", "gpt-6-2-sol"], "gpt astra 6/6.2": ["gpt-6-astra", "gpt-6-2-astra"], "gemini 3.8 flash": ["gemini-3-8-flash"], "grok 4.7": ["grok-4-7"]}
base = lambda a: (a["metac-autocast"] + a["metac-autocast-experimental"]) / 2
R = {}
for k, us in fam.items():
    r = [(A[s]["metac-agent-" + u] - base(A[s]), d[s]["q"]) for u in us for s in M if "metac-agent-" + u in A[s]]
    f = [(FQ["metac-agent-" + u][0] - base({x: y[0] for x, y in FQ.items()}), FQ["metac-agent-" + u][1]) for u in us if "metac-agent-" + u in FQ]
    x, w = np.array(r + f).T; m = np.average(x, weights=w); R[k] = m
    print(f"  {k:22s} mini {np.mean([a for a, _ in r]):+5.1f} ({len(r)} rounds) | fall {f[0][0] if f else float('nan'):+5.1f} (n={f[0][1] if f else 0}) | pooled {m:+5.1f} +- {np.sqrt(np.average((x-m)**2, weights=w)/max(len(x)-1,1)):.1f}")
