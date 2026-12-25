"""Past bot-tournament leaderboards through the official API (paced), saved to data/leaderboards.json (not committed)."""
import json, sys, time
import requests
from dotenv import dotenv_values
sys.stdout.reconfigure(encoding="utf-8")
h = {"Authorization": "Token " + dotenv_values(".env")["METACULUS_TOKEN"].strip()}
S = sys.argv[1:]; out = {}
for s in S:
    r = requests.get(f"https://www.metaculus.com/api/projects/tournaments/{s}/", headers=h, timeout=30); time.sleep(2.5)
    if not r.ok: print(s, r.status_code); continue
    d = r.json(); r = requests.get(f"https://www.metaculus.com/api/leaderboards/project/{d['id']}/", headers=h, timeout=30); time.sleep(2.5)
    if not r.ok: print(s, "lb", r.status_code); continue
    j = r.json(); L = j[0] if isinstance(j, list) else j; L = L["results"][0] if L.get("results") else L
    E = [dict(u=(e.get("user") or {}).get("username") or e.get("aggregation_method") or "?", s=e["score"], p=e.get("prize") or 0, n=e.get("contribution_count"), r=e.get("rank"),
              x=bool(e.get("excluded") or e.get("exclusion_status"))) for e in L.get("entries", []) if e.get("score") is not None]
    out[s] = dict(q=d.get("questions_count"), pool=d.get("prize_pool"), fin=L.get("finalized"), start=str(d.get("start_date"))[:10], entries=E)
    paid = [e for e in E if e["p"] > 0]
    print(s, "| q", d.get("questions_count"), "| pool", d.get("prize_pool"), "| final", L.get("finalized"), "| n", len(E), "| paid", len(paid), "| top", round(E[0]["s"]) if E else None, "| lowest paid", [(e["r"], round(e["s"]), round(e["p"])) for e in paid[-1:]], "| top prize", round(max([e["p"] for e in E], default=0)))
json.dump(out, open("data/leaderboards.json", "w", encoding="utf-8"))
