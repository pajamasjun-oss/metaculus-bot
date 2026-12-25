"""Same AI model, two ways of working, same tournaments: Metaculus house bots metac-agent-X vs metac-X+asknews.
Needs data/leaderboards.json (analysis/leaderboards.py)."""
import json, sys, numpy as np
sys.stdout.reconfigure(encoding="utf-8")
d = json.load(open("data/leaderboards.json", encoding="utf-8"))
P = {"opus-5-5": "claude-opus-5-5-high", "fable-5-1": "claude-fable-5-1-high", "gpt-6-astra": "gpt-6-astra-high", "gpt-6-1-sol": "gpt-6-1-sol-high",
     "gemini-4-argon": "gemini-4-argon-high", "gemini-3-8-flash": "gemini-3-8-flash", "grok-4-7": "grok-4-7-high", "kimi-k3": "kimi-k3",
     "qwen-3-8-max": "qwen-3-8-max", "glm-5-3": "glm-5-3"}
A = {k: ("claude-" if k.split("-")[0] in ("opus", "fable") else "") + k for k in P}
M = [s for s in d if s.startswith("minibench-")]
get = lambda s, u: next((e["s"] / e["n"] for e in d[s]["entries"] if e["u"] == u and (e["n"] or 0) >= 40), None)
G = []
print(f"{'model':18s} mini: agent simple diff (rounds) | fall season: agent simple")
for k in P:
    r = [(get(s, "metac-agent-" + A[k]), get(s, f"metac-{P[k]}+asknews")) for s in M]; r = [x for x in r if None not in x]
    if not r: continue
    a, b = np.mean(r, 0); G += [x - y for x, y in r]; f = "fall-futureeval-2026"
    fa, fb = get(f, "metac-agent-" + A[k]), get(f, f"metac-{P[k]}+asknews")
    print(f"{k:18s} {a:5.1f} {b:5.1f} {a-b:+5.1f} ({len(r)}) | {fa and round(fa,1)} {fb and round(fb,1)}")
G = np.array(G); print(f"mini mean diff {G.mean():+.1f}, agent better in {np.mean(G>0):.0%} of {len(G)} pairs")
print("\nscore per question needed for the lowest prize / top prize")
for s in d:
    e = [x for x in d[s]["entries"] if x["p"] > 0]
    if e: print(f"  {s:24s} {e[-1]['s']/e[-1]['n']:5.1f} (${e[-1]['p']:.0f})  {e[0]['s']/e[0]['n']:5.1f} (${max(x['p'] for x in e):.0f})  paid {len(e)} of {sum(not x['x'] for x in d[s]['entries'])}")
for s in ("fall-futureeval-2026", "summer-futureeval-2026"):
    print(s, "total score -> prize:", [(round(e["s"]), round(e["p"])) for e in d[s]["entries"] if e["p"] > 0][::10])
print("\nscore pt/q -> mini prize (average over rounds, as an extra entrant)")
for t in (0, 3, 6, 9, 12, 15, 18):
    v = []
    for s in M:
        q = d[s]["q"]; mine = t * q; pay = [x for x in d[s]["entries"] if x["p"] > 0]
        v.append(float(np.interp(mine, [x["s"] for x in pay][::-1], [x["p"] for x in pay][::-1])) if mine >= pay[-1]["s"] else 0)
    print(f"  {t:2d}: ${np.mean(v):.0f} average, paid in {np.mean(np.array(v)>0):.0%} of rounds")
