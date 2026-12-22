"""Analyse past bot-tournament questions (data/ from fetch_questions.py + binary_outcomes.txt)."""
import json, math, re
from collections import Counter, defaultdict
from pathlib import Path

D = Path(__file__).resolve().parent.parent / "data"
SEASONS = ["spring-aib-2026", "summer-futureeval-2026", "fall-futureeval-2026"]
posts = {}
for s in SEASONS:
    for p in json.loads((D / f"{s}.json").read_text(encoding="utf-8")):
        p["_season"] = s
        posts[p["id"]] = p

print("=== Question types (resolved, 3 seasons) ===")
tc = Counter(p["question"]["type"] for p in posts.values())
for k, v in tc.most_common():
    print(f"  {k:16s} {v:4d}  {v/len(posts):.0%}")

cat = Counter()
for p in posts.values():
    cs = [c["name"] for c in (p.get("projects", {}).get("category") or [])] or ["(none)"]
    for c in cs:
        cat[c] += 1
print("\n=== Categories (a question can have several) ===")
for k, v in cat.most_common(15):
    print(f"  {k:32s} {v:4d}")

FIN = re.compile(r"\b(S&P|Nasdaq|Dow|stock|share price|index|bitcoin|BTC|ether|crypto|yield|Treasury|exchange rate|USD|EUR|JPY|oil|Brent|WTI|gold|price of|close at|closing price|CPI|inflation|unemployment|GDP|payroll|interest rate|Fed funds|VIX)\b", re.I)
fin = [p for p in posts.values() if FIN.search(p["title"])]
fin_num = [p for p in fin if p["question"]["type"] in ("numeric", "discrete", "date")]
print(f"\n=== Finance/economy-looking titles: {len(fin)} ({len(fin)/len(posts):.0%}); of which numeric/discrete: {len(fin_num)} ({len(fin_num)/len(posts):.0%} of all) ===")
for p in fin_num[:12]:
    print("   -", p["title"][:100])

# ---- binary outcomes vs bot consensus ----
rows = []
for tok in (D / "binary_outcomes.txt").read_text().split():
    pid, y, med, mean = tok.split(":")
    pid = int(pid)
    if pid in posts:
        rows.append((pid, int(y), float(med), float(mean) if mean else None))
print(f"\n=== Binary questions with outcome + bot consensus: {len(rows)} ===")
yes = sum(r[1] for r in rows)
print(f"  resolved YES: {yes}/{len(rows)} = {yes/len(rows):.0%};  mean bot-median forecast = {sum(r[2] for r in rows)/len(rows):.0%}")

def logscore(p, y):
    p = min(max(p, 0.001), 0.999)
    return math.log(p if y else 1 - p)

print("\n  Calibration of bot-consensus (median):")
buckets = defaultdict(list)
for _, y, m, _ in rows:
    buckets[min(int(m * 10), 9)].append(y)
for b in sorted(buckets):
    ys = buckets[b]
    print(f"   forecast {b*10:2d}-{b*10+10:3d}%: n={len(ys):3d}  actual YES={sum(ys)/len(ys):.0%}")

def transform(p, k=1.0, shift=0.0):
    p = min(max(p, 0.001), 0.999)
    l = math.log(p / (1 - p)) * k + shift
    return 1 / (1 + math.exp(-l))

def avg_ls(rs, k, sh, col=2):
    return sum(logscore(transform(r[col], k, sh), r[1]) for r in rs) / len(rs)

base = avg_ls(rows, 1, 0)
best = max(((k / 10, sh / 10) for k in range(6, 21) for sh in range(-10, 11)), key=lambda t: avg_ls(rows, *t))
print(f"\n  avg log score as-is: {base:.4f}; best in-sample transform k={best[0]} shift={best[1]} -> {avg_ls(rows,*best):.4f}")
print(f"  median vs mean of bots: median {avg_ls(rows,1,0,2):.4f}  mean {avg_ls([r for r in rows if r[3] is not None],1,0,3):.4f}")
# out-of-sample: fit on spring+summer, test on fall
train = [r for r in rows if posts[r[0]]["_season"] != "fall-futureeval-2026"]
test = [r for r in rows if posts[r[0]]["_season"] == "fall-futureeval-2026"]
bt = max(((k / 10, sh / 10) for k in range(6, 21) for sh in range(-10, 11)), key=lambda t: avg_ls(train, *t))
print(f"  out-of-sample (fit spring+summer n={len(train)}, test fall n={len(test)}): k={bt[0]} shift={bt[1]}  test as-is {avg_ls(test,1,0):.4f} -> transformed {avg_ls(test,*bt):.4f}")

print("\n  Yes-rate vs forecast by category (binary):")
bc = defaultdict(list)
for pid, y, m, _ in rows:
    for c in [c["name"] for c in (posts[pid].get("projects", {}).get("category") or [])] or ["(none)"]:
        bc[c].append((y, m))
for c, v in sorted(bc.items(), key=lambda kv: -len(kv[1]))[:10]:
    ls = sum(logscore(m, y) for y, m in v) / len(v)
    print(f"   {c:30s} n={len(v):3d} yes={sum(y for y,_ in v)/len(v):.0%} fcst={sum(m for _,m in v)/len(v):.0%} logscore={ls:.3f}")

print("\n  Worst misses (bot consensus confident and wrong):")
for pid, y, m, _ in sorted(rows, key=lambda r: logscore(r[2], r[1]))[:8]:
    print(f"   {'YES' if y else 'NO ':3s} fcst={m:.0%}  {posts[pid]['title'][:90]}")
