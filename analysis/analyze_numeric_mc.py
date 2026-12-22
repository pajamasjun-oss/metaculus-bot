"""Numeric/discrete and multiple-choice check of past bot-consensus forecasts.

Inputs: data/<season>.json (fetch_questions.py) and data/numeric_mc_outcomes.txt
(resolution + bot-consensus quartiles/option probs, read from public question pages).
"""
import html, json, math
from collections import defaultdict
from pathlib import Path

D = Path(__file__).resolve().parent.parent / "data"
SEASONS = ["spring-aib-2026", "summer-futureeval-2026", "fall-futureeval-2026"]
posts = {p["id"]: dict(p, _season=s) for s in SEASONS for p in json.loads((D / f"{s}.json").read_text(encoding="utf-8"))}
num_txt, mc_txt = (D / "numeric_mc_outcomes.txt").read_text(encoding="utf-8").split("##MC##")


def loc(x, sc):
    lo, hi, z = sc["range_min"], sc["range_max"], sc.get("zero_point")
    if z is None:
        return (x - lo) / (hi - lo)
    r = (hi - z) / (lo - z)
    return math.log((x - lo) * (r - 1) / (hi - lo) + 1) / math.log(r)


# ---------- numeric / discrete ----------
rows = []
for tok in num_txt.split():
    pid, res, qs = tok.split("|")
    p = posts.get(int(pid))
    if not p or res == "annulled":
        continue
    q1, med, q3 = map(float, qs.split(","))
    sc = p["question"]["scaling"]
    if res == "below_lower_bound":
        x = -0.01
    elif res == "above_upper_bound":
        x = 1.01
    else:
        x = loc(float(res), sc)
    rows.append(dict(pid=int(pid), type=p["question"]["type"], x=x, q1=q1, med=med, q3=q3, season=p["_season"],
                     log=sc.get("zero_point") is not None, title=p["title"]))

n = len(rows)
below_q1 = sum(r["x"] < r["q1"] for r in rows)
above_q3 = sum(r["x"] > r["q3"] for r in rows)
inside = n - below_q1 - above_q3
below_med = sum(r["x"] < r["med"] for r in rows)
print(f"=== Numeric+discrete with outcome: {n} ===")
print(f"  inside bot middle-50% range: {inside/n:.0%}  (ideal 50%)")
print(f"  below 25th pct: {below_q1/n:.0%}  above 75th pct: {above_q3/n:.0%}  (ideal 25% / 25%)")
print(f"  below median: {below_med/n:.0%} (ideal 50%)")
oob = [r for r in rows if r["x"] < 0 or r["x"] > 1]
print(f"  outcome outside question range: {len(oob)} ({len(oob)/n:.0%}): below {sum(r['x']<0 for r in oob)}, above {sum(r['x']>1 for r in oob)}")
for t in ("numeric", "discrete"):
    rs = [r for r in rows if r["type"] == t]
    ins = sum(r["q1"] <= r["x"] <= r["q3"] for r in rs)
    print(f"  {t:9s} n={len(rs):3d} inside IQR {ins/len(rs):.0%}  below Q1 {sum(r['x']<r['q1'] for r in rs)/len(rs):.0%}  above Q3 {sum(r['x']>r['q3'] for r in rs)/len(rs):.0%}")

# how far outside: in units of the IQR
dist = []
for r in rows:
    w = max(r["q3"] - r["q1"], 1e-4)
    d = (r["q1"] - r["x"]) / w if r["x"] < r["q1"] else (r["x"] - r["q3"]) / w if r["x"] > r["q3"] else 0
    dist.append(d)
dist.sort()
print(f"  distance outside IQR (in IQR widths): median {dist[n//2]:.2f}, 75th {dist[3*n//4]:.2f}, 90th {dist[9*n//10]:.2f}")
# a normal dist has 25%/25% outside IQR; outside by >1 IQR width ~ 4.3% total each side... compute expected
print("  (for a normal distribution: P(outside by >0.5 IQR)=~8%, >1 IQR=~0.7%)")
print(f"  observed: >0.5 IQR {sum(d>0.5 for d in dist)/n:.0%},  >1 IQR {sum(d>1 for d in dist)/n:.0%}")
nar = [r["q3"] - r["q1"] for r in rows]
print(f"  bot IQR width as share of question range: median {sorted(nar)[n//2]:.2f}")
print("  Worst misses (far outside the bot range):")
for r, d in sorted(zip(rows, dist), key=lambda t: -t[1])[:8]:
    print(f"   {d:4.1f} IQRs  {'above' if r['x']>r['q3'] else 'below'}  {r['title'][:90]}")

# ---------- multiple choice ----------
mrows = []
for line in mc_txt.strip().splitlines():
    pid, res, probs = line.rsplit("|", 1)[0].split("|", 1) + [line.rsplit("|", 1)[1]]
    p = posts.get(int(pid))
    if not p or res == "annulled":
        continue
    opts = [html.unescape(o).strip() for o in p["question"]["options"]]
    ps = list(map(float, probs.split(",")))
    res = html.unescape(res).replace("$$", "$").strip()
    idx = next((i for i, o in enumerate(opts) if o == res or o.replace("$$", "$") == res), None)
    if idx is None or len(ps) != len(opts):
        print("  !! unmatched MC", pid, res, opts)
        continue
    mrows.append(dict(pid=int(pid), ps=ps, k=idx, season=p["_season"], title=p["title"]))

print(f"\n=== Multiple choice with outcome: {len(mrows)} ===")
fav = sum(max(range(len(r["ps"])), key=r["ps"].__getitem__) == r["k"] for r in mrows)
print(f"  favourite option won: {fav/len(mrows):.0%};  avg prob given to favourite: {sum(max(r['ps']) for r in mrows)/len(mrows):.0%}")
b = defaultdict(lambda: [0, 0])
for r in mrows:
    for i, pr in enumerate(r["ps"]):
        k = min(int(pr * 10), 9)
        b[k][0] += 1
        b[k][1] += i == r["k"]
print("  Calibration over all options:")
for k in sorted(b):
    print(f"   forecast {k*10:2d}-{k*10+10:3d}%: n={b[k][0]:3d}  actually happened {b[k][1]/b[k][0]:.0%}")


def power(ps, a):
    q = [max(x, 1e-4) ** a for x in ps]
    s = sum(q)
    return [x / s for x in q]


def mls(rs, a):
    return sum(math.log(max(power(r["ps"], a)[r["k"]], 1e-4)) for r in rs) / len(rs)


print("  avg log score of winning option, by sharpening power a (1.0 = as is):")
print("   " + "  ".join(f"a={a}: {mls(mrows,a):.4f}" for a in (0.8, 1.0, 1.15, 1.3, 1.5)))
train = [r for r in mrows if r["season"] != "fall-futureeval-2026"]
test = [r for r in mrows if r["season"] == "fall-futureeval-2026"]
ba = max([x / 20 for x in range(14, 41)], key=lambda a: mls(train, a))
print(f"   out-of-sample: fit spring+summer (n={len(train)}) a={ba}; fall n={len(test)} as-is {mls(test,1):.4f} -> {mls(test,ba):.4f}")
