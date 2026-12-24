"""Free practice for sources.py: open source links named in BTF-3 questions and see which can be read.

    .venv/Scripts/python.exe analysis/practice_sources.py URLS.json A|B [N]
One link per site; sites are split into set A (used to fix problems) and set B (check only).
"""
import asyncio, hashlib, json, sys, time
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")
import httpx, sources


async def main(path, part, n):
    sites = Counter(); pick = {}
    for q in json.load(open(path, encoding="utf-8")):
        for u in sources.extract_urls(q["crit"]):
            h = (urlparse(u).hostname or "").replace("www.", "")
            sites[h] += 1
            if len(urlparse(u).path) > len(urlparse(pick.get(h, ("",))[0]).path):
                pick[h] = (u, q)
    use = [h for h, _ in sites.most_common() if (int(hashlib.md5(h.encode()).hexdigest(), 16) % 2 == 0) == (part == "A")
           and not sources._host_in(h, sources.BLOCKED)][:n]
    sem = asyncio.Semaphore(30); t0 = time.time()
    async with httpx.AsyncClient(headers=sources.HEADERS, timeout=15) as c:
        async def one(h):
            async with sem:
                try:
                    return h, await asyncio.wait_for(sources.fetch(c, pick[h][0]), 30)
                except asyncio.TimeoutError:
                    return h, sources.Page(pick[h][0], "error", note="timeout")
        res = await asyncio.gather(*(one(h) for h in use))
    st = Counter(p.status for _, p in res); w = Counter()
    for h, p in res: w[p.status] += sites[h]
    print(f"set {part}: {len(res)} sites in {time.time()-t0:.0f}s | readable {st['ok']/len(res):.0%} of sites, {w['ok']/sum(w.values()):.0%} of links | {dict(st)}")
    for h, p in res:
        if p.status != "ok":
            print(f"  {p.status:9} x{sites[h]:<3} {p.url[:110]} {p.note}")
        elif len(p.text) < 700:
            print(f"  short ok  x{sites[h]:<3} {p.url[:90]} -> {p.text[:160]!r}")

asyncio.run(main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 120))
