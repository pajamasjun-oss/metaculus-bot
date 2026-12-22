"""Find main-site 'twin' questions for past bot-tournament questions (same/similar title).

Output: data/twins.json  {bot_post_id: [candidate, ...]} with similarity, type, projects, forecasters.
Uses the bot token (read-only search API). Polite pacing.
"""
import difflib, json, re, sys, time
from pathlib import Path

import dotenv, requests

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "data"
TOKEN = dotenv.dotenv_values(ROOT / ".env")["METACULUS_TOKEN"].strip()
H = {"Authorization": f"Token {TOKEN}"}
SEASONS = ["spring-aib-2026", "summer-futureeval-2026", "fall-futureeval-2026"]
BOT_PROJECTS = {"spring-aib-2026", "summer-futureeval-2026", "fall-futureeval-2026", "minibench", "bot-testing-area"}


def norm(s: str) -> str:
    s = s.lower().replace("’", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9%$.,' ]", " ", s)).strip()


def projects(x):
    pr = x.get("projects") or {}
    out = set()
    for k in ("tournament", "question_series", "community", "index"):
        for t in pr.get(k) or []:
            if t.get("slug"):
                out.add(t["slug"])
    dp = pr.get("default_project") or {}
    if dp.get("slug"):
        out.add(dp["slug"])
    return sorted(out)


out_path = D / "twins.json"
twins = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() else {}
posts = [p for s in SEASONS for p in json.loads((D / f"{s}.json").read_text(encoding="utf-8"))]
for i, p in enumerate(posts):
    key = str(p["id"])
    if key in twins:
        continue
    q = re.sub(r"[?\"]", " ", p["title"])[:110]
    for attempt in range(3):
        try:
            r = requests.get("https://www.metaculus.com/api/posts/", params={"search": q, "limit": 8}, headers=H, timeout=40)
            if r.status_code == 429:
                time.sleep(20)
                continue
            r.raise_for_status()
            res = r.json().get("results", [])
            break
        except Exception as e:
            print("err", p["id"], e, file=sys.stderr)
            time.sleep(5)
            res = []
    cands = []
    for x in res:
        if x["id"] == p["id"]:
            continue
        prj = projects(x)
        sim = difflib.SequenceMatcher(None, norm(p["title"]), norm(x["title"])).ratio()
        if sim < 0.6:
            continue
        qq = x.get("question") or {}
        cands.append(dict(id=x["id"], title=x["title"], sim=round(sim, 3), type=qq.get("type"),
                          projects=prj, bot_project=bool(set(prj) & BOT_PROJECTS),
                          forecasters=x.get("nr_forecasters"), open_time=qq.get("open_time"),
                          cp_reveal_time=qq.get("cp_reveal_time"), qid=qq.get("id")))
    twins[key] = cands
    if i % 25 == 0:
        out_path.write_text(json.dumps(twins, indent=0), encoding="utf-8")
        print(f"{i}/{len(posts)}", flush=True)
    time.sleep(2.5)  # Metaculus rate-limits (Cloudflare 1015) - keep this slow
out_path.write_text(json.dumps(twins, indent=0), encoding="utf-8")
human = {k: [c for c in v if not c["bot_project"] and c["sim"] >= 0.85] for k, v in twins.items()}
print("done; posts with human-site twin (sim>=0.85):", sum(bool(v) for v in human.values()), "/", len(twins))
