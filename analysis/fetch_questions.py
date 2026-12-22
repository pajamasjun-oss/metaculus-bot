"""Download resolved questions from past bot tournaments into data/ (gitignored).
Usage: .venv\\Scripts\\python.exe analysis\\fetch_questions.py summer-futureeval-2026 spring-aib-2026
"""
import json, sys, time
from pathlib import Path
import requests
from dotenv import dotenv_values

TOKEN = dotenv_values(Path(__file__).resolve().parent.parent / ".env")["METACULUS_TOKEN"].strip()
H = {"Authorization": f"Token {TOKEN}"}
OUT = Path(__file__).resolve().parent.parent / "data"
OUT.mkdir(exist_ok=True)

for slug in sys.argv[1:]:
    posts, offset = [], 0
    while True:
        r = requests.get("https://www.metaculus.com/api/posts/", headers=H, timeout=60,
                         params={"tournaments": slug, "statuses": "resolved", "limit": 100,
                                 "offset": offset, "with_cp": "true", "include_cp_history": "false"})
        r.raise_for_status()
        res = r.json().get("results", [])
        posts += res
        if len(res) < 100:
            break
        offset += 100
        time.sleep(1)
    (OUT / f"{slug}.json").write_text(json.dumps(posts), encoding="utf-8")
    print(slug, len(posts), "resolved posts")
