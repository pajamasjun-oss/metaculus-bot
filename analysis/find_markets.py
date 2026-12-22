"""How many past bot questions had a matching prediction market?

Checks Polymarket, Manifold and Kalshi for the 785 past FutureEval bot questions.
Only question titles, types and dates are used (fields the official API always returns).

Stages (each cached in data/, rerun to resume):
  queries  Haiku writes 2 short search queries per question      -> data/market_queries.json
  search   Polymarket + Manifold search, Kalshi series matched    -> data/market_candidates.json
           locally; keeps markets that were trading when the
           bot question opened
  judge    Haiku grades the best candidate per source             -> data/market_judged.json
  kalshi   for Kalshi same/close matches, check a market in that series  -> data/market_kalshi_live.json
           was open when the bot question opened, and how much it traded
  report   coverage tables

Usage: python analysis/find_markets.py queries|search|judge|kalshi|report
All three market APIs are public and documented for programmatic use; requests are paced.

MARKET_SOURCES (default "mf") picks which sites are searched online: "mf" = Manifold,
"pm" = Polymarket. Kalshi series are always matched from one cached list.
Polymarket is blocked in South Korea (KCSC order, 2026-08-18): do not search it from a
Korean connection, and never try to get around that block.
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import re
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import dotenv
import requests

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
dotenv.load_dotenv(ROOT / ".env")
sys.stdout.reconfigure(encoding="utf-8")

SEASONS = ["spring-aib-2026", "summer-futureeval-2026", "fall-futureeval-2026"]
JUDGE_MODEL = "openrouter/anthropic/claude-haiku-5.5"
PACE = 1.2  # seconds between requests to the same site

Q_FILE = DATA / "market_queries.json"
C_FILE = DATA / "market_candidates.json"
J_FILE = DATA / "market_judged.json"
KALSHI_SERIES = DATA / "kalshi_series.json"

S = requests.Session()
S.headers["User-Agent"] = "study9-research/0.1 (forecasting bot research)"
_last: dict[str, float] = {}


def get(site: str, url: str, **params):
    for attempt in range(5):
        wait = PACE - (time.time() - _last.get(site, 0))
        if wait > 0:
            time.sleep(wait)
        _last[site] = time.time()
        try:
            r = S.get(url, params=params, timeout=30)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 429:
                time.sleep(30 * (attempt + 1))
                continue
            print(f"  {site} HTTP {r.status_code}: {r.text[:120]}")
        except Exception as e:  # network hiccup
            print(f"  {site} {type(e).__name__}")
        time.sleep(3 * (attempt + 1))
    return None


def ts(s: str | None) -> float | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def day(t: float | None) -> str:
    if not t:
        return "?"
    try:
        return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")
    except (OSError, OverflowError, ValueError):  # e.g. Manifold "never closes" dates
        return "far future"


def load_questions() -> list[dict]:
    out = []
    for s in SEASONS:
        for p in json.load(open(DATA / f"{s}.json", encoding="utf-8")):
            q = p.get("question")
            if not q:
                continue
            out.append(dict(
                pid=str(p["id"]), season=s.split("-")[0], type=q["type"], title=p["title"],
                open=ts(q.get("open_time")), resolve=ts(q.get("scheduled_resolve_time")),
            ))
    return out


def load(path: Path) -> dict:
    return json.load(open(path, encoding="utf-8")) if path.exists() else {}


def save(path: Path, obj) -> None:
    tmp = path.with_suffix(".tmp")
    json.dump(obj, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    tmp.replace(path)


def parse_json(text: str):
    m = re.search(r"\{.*\}", text, re.S)
    return json.loads(m.group(0)) if m else None


# ---------------------------------------------------------------- queries
QUERY_PROMPT = """For each forecasting question below, write 2 different short search queries (2-5 words each) that would find a prediction market on the same event on Polymarket, Kalshi or Manifold.
Use the key names and the event (e.g. "Fed decision September", "Zambia presidential election", "Brent oil price"). Avoid dates unless they define the event. Query 2 should be broader than query 1.
Return JSON only: {{"<id>": ["query 1", "query 2"], ...}}

{items}"""


async def stage_queries(qs: list[dict]) -> None:
    from forecasting_tools import GeneralLlm
    llm = GeneralLlm(JUDGE_MODEL, temperature=0, timeout=120, allowed_tries=3)
    done = load(Q_FILE)
    todo = [q for q in qs if q["pid"] not in done]
    for i in range(0, len(todo), 30):
        batch = todo[i:i + 30]
        items = "\n".join(f'{q["pid"]}: {q["title"]}' for q in batch)
        try:
            res = parse_json(await llm.invoke(QUERY_PROMPT.format(items=items))) or {}
        except Exception as e:
            print("query batch failed:", type(e).__name__, e)
            continue
        for q in batch:
            v = res.get(q["pid"])
            if isinstance(v, list) and v:
                done[q["pid"]] = [str(x) for x in v[:2]]
        save(Q_FILE, done)
        print(f"queries {len(done)}/{len(qs)}")


# ---------------------------------------------------------------- search
def live_at(start: float | None, end: float | None, t: float | None) -> bool:
    if t is None or start is None:
        return False
    return start <= t and (end is None or end >= t)


def search_polymarket(query: str, t_open: float | None) -> list[dict]:
    d = get("pm", "https://gamma-api.polymarket.com/public-search", q=query, limit_per_type=12) or {}
    out = []
    for e in d.get("events") or []:
        start = ts(e.get("startDate")) or ts(e.get("creationDate"))
        end = max(filter(None, [ts(e.get("endDate")), ts(e.get("closedTime"))]), default=None)
        mk = [m.get("groupItemTitle") or m.get("question") or "" for m in (e.get("markets") or [])]
        out.append(dict(
            src="pm", id=str(e.get("id")), title=e.get("title") or "", slug=e.get("slug"),
            start=start, end=end, volume=round(e.get("volume") or 0),
            markets=[x for x in mk if x][:8], live=live_at(start, end, t_open),
        ))
    return out


def search_manifold(query: str, t_open: float | None) -> list[dict]:
    d = get("mf", "https://api.manifold.markets/v0/search-markets", term=query, limit=12, filter="all") or []
    out = []
    for m in d:
        start = (m.get("createdTime") or 0) / 1000 or None
        endms = m.get("resolutionTime") or m.get("closeTime")
        end = endms / 1000 if endms else None
        out.append(dict(
            src="mf", id=m.get("id"), title=m.get("question") or "", url=m.get("url"),
            start=start, end=end, traders=m.get("uniqueBettorCount") or 0,
            kind=m.get("outcomeType"), live=live_at(start, end, t_open),
        ))
    return out


TOKEN = re.compile(r"[a-z0-9]+")
STOP = set("the a an of in on at for to by will be is are what which who how many much and or vs with from".split())


def toks(s: str) -> set[str]:
    return {w for w in TOKEN.findall(s.lower()) if w not in STOP and len(w) > 1}


class KalshiIndex:
    def __init__(self):
        if not KALSHI_SERIES.exists():
            d = get("ks", "https://api.elections.kalshi.com/trade-api/v2/series") or {}
            save(KALSHI_SERIES, d.get("series") or [])
        series = load(KALSHI_SERIES) if KALSHI_SERIES.exists() else []
        self.series = [s for s in series if "test" not in (s.get("title") or "").lower().split()]
        # ticker without the KX prefix adds short names such as FED, CPI, GDP
        self.docs = [toks(f'{s.get("title", "")} {" ".join(s.get("tags") or [])} '
                          f'{re.sub("^KX", "", s.get("ticker") or "")}') for s in self.series]
        df = Counter(w for d in self.docs for w in d)
        n = max(len(self.docs), 1)
        self.idf = {w: math.log(n / c) for w, c in df.items()}

    def _top(self, query: str, k: int) -> list[tuple[float, dict]]:
        qt = toks(query)
        scored = []
        for s, d in zip(self.series, self.docs):
            common = qt & d
            if common:
                scored.append((sum(self.idf.get(w, 0) for w in common) / (1 + 0.15 * len(d)), s))
        scored.sort(key=lambda x: -x[0])
        return [(sc, s) for sc, s in scored[:k] if sc >= 2.0]

    def match(self, queries: list[str], k: int = 5) -> list[dict]:
        """Top k series for each query (and for all queries together), merged."""
        seen, out = set(), []
        for q in [" ".join(queries)] + list(queries):
            for sc, s in self._top(q, k):
                if s.get("ticker") in seen:
                    continue
                seen.add(s.get("ticker"))
                out.append(dict(src="ks", id=s.get("ticker"), title=s.get("title"), category=s.get("category"),
                                frequency=s.get("frequency"), score=round(sc, 2)))
        return out[:10]


SEARCHERS = {"pm": search_polymarket, "mf": search_manifold}


def stage_search(qs: list[dict]) -> None:
    queries = load(Q_FILE)
    cands = load(C_FILE)
    ks = KalshiIndex()
    sources = [x for x in os.environ.get("MARKET_SOURCES", "mf").split(",") if x in SEARCHERS]
    todo = [q for q in qs if q["pid"] in queries
            and any(src not in cands.get(q["pid"], {}) for src in sources + ["ks"])]
    print(f"search {sources}: {len(todo)} questions to do, Kalshi series {len(ks.series)}")
    for n, q in enumerate(todo, 1):
        qq = queries[q["pid"]]
        entry = cands.setdefault(q["pid"], {})
        for src in sources:
            if src in entry:
                continue
            res: dict[str, dict] = {}
            for i, query in enumerate(qq):
                if i > 0 and sum(c["live"] for c in res.values()) >= 3:
                    break
                for c in SEARCHERS[src](query, q["open"]):
                    res.setdefault(c["id"], c)
            entry[src] = list(res.values())
        entry["ks"] = ks.match(qq)
        if n % 10 == 0 or n == len(todo):
            save(C_FILE, cands)
            print(f"search {len(cands)}/{len(qs)}", flush=True)


# ---------------------------------------------------------------- judge
JUDGE_PROMPT = """You match a forecasting question to prediction markets.

Question (opened {open_date}, type: {qtype}): "{title}"

Candidate markets{note}:
{cands}

For each source pick the single best candidate and grade it:
- same: the same event and essentially the same resolution condition, or the question's answer can be read directly from the market (e.g. a bracket/threshold ladder on the same quantity and date, or one option of a multi-outcome market)
- close: the same event or quantity but a different threshold, date or wording; the price is still strongly informative
- related: same topic, only weakly informative
- none: nothing useful
Return JSON only: {{"polymarket": {{"id": "P1 or null", "grade": "same|close|related|none"}}, "manifold": {{...}}, "kalshi": {{...}}}}"""


def fmt_cands(c: dict) -> tuple[str, dict]:
    lines, ids = [], {}
    for i, x in enumerate([x for x in c.get("pm", []) if x["live"]][:10], 1):
        key = f"P{i}"
        ids[key] = x
        mk = f' (options: {"; ".join(x["markets"][:6])})' if len(x["markets"]) > 1 else ""
        lines.append(f'[{key}] Polymarket: "{x["title"]}"{mk} trading {day(x["start"])}..{day(x["end"])}, volume ${x["volume"]:,}')
    for i, x in enumerate([x for x in c.get("mf", []) if x["live"]][:10], 1):
        key = f"M{i}"
        ids[key] = x
        lines.append(f'[{key}] Manifold: "{x["title"]}" ({x["kind"]}) {day(x["start"])}..{day(x["end"])}, {x["traders"]} traders')
    for i, x in enumerate(c.get("ks", [])[:10], 1):
        key = f"K{i}"
        ids[key] = x
        lines.append(f'[{key}] Kalshi series: "{x["title"]}" ({x["category"]}, {x["frequency"]}) - recurring; a market for this date is likely but not checked')
    return "\n".join(lines), ids


async def stage_judge(qs: list[dict]) -> None:
    from forecasting_tools import GeneralLlm
    llm = GeneralLlm(JUDGE_MODEL, temperature=0, timeout=90, allowed_tries=3)
    cands = load(C_FILE)
    judged = load(J_FILE)
    todo = [q for q in qs if q["pid"] in cands and q["pid"] not in judged]
    sem = asyncio.Semaphore(3)

    async def one(q):
        text, ids = fmt_cands(cands[q["pid"]])
        if not ids:
            judged[q["pid"]] = {s: {"id": None, "grade": "none"} for s in ("polymarket", "manifold", "kalshi")}
            return
        prompt = JUDGE_PROMPT.format(open_date=day(q["open"]), qtype=q["type"], title=q["title"],
                                     note=" (Polymarket/Manifold ones were trading on that date)", cands=text)
        async with sem:
            try:
                res = parse_json(await llm.invoke(prompt)) or {}
            except Exception as e:
                print("judge failed", q["pid"], type(e).__name__)
                return
        out = {}
        for s in ("polymarket", "manifold", "kalshi"):
            v = res.get(s) or {}
            key = v.get("id") if isinstance(v, dict) else None
            grade = (v.get("grade") if isinstance(v, dict) else None) or "none"
            m = ids.get(key) if key else None
            out[s] = {"id": key, "grade": grade if m else "none",
                      "title": m["title"] if m else None,
                      "ref": (m.get("slug") or m.get("url") or m.get("id")) if m else None,
                      "size": (m.get("volume") or m.get("traders")) if m else None}
        judged[q["pid"]] = out

    for i in range(0, len(todo), 30):
        await asyncio.gather(*(one(q) for q in todo[i:i + 30]))
        save(J_FILE, judged)
        print(f"judged {len(judged)}/{len(qs)}", flush=True)


# ---------------------------------------------------------------- kalshi live check
K_FILE = DATA / "market_kalshi_live.json"


KS_CACHE = DATA / "kalshi_markets_cache.json"
KS_FROM = ts("2026-01-01T00:00:00Z")  # oldest bot question in the data


def kalshi_series_markets(ticker: str) -> list[dict]:
    """All markets of a series that closed after KS_FROM, from both the live and the
    historical endpoint (Kalshi moves markets settled before its cutoff to /historical)."""
    out, seen = [], set()
    base = "https://api.elections.kalshi.com/trade-api/v2"
    for path, extra in (("/markets", {"min_close_ts": int(KS_FROM)}), ("/historical/markets", {})):
        cursor = None
        for _ in range(40):
            params = dict(series_ticker=ticker, limit=1000, **extra)
            if cursor:
                params["cursor"] = cursor
            d = get("ks", base + path, **params) or {}
            page = d.get("markets") or []
            for m in page:
                if m.get("ticker") in seen:
                    continue
                seen.add(m.get("ticker"))
                out.append(dict(e=m.get("event_ticker"), o=m.get("open_time"), c=m.get("close_time"),
                                v=float(m.get("volume_fp") or m.get("volume") or 0), r=m.get("result")))
            cursor = d.get("cursor")
            # historical pages come newest first: stop once we are past KS_FROM
            closes = [ts(m.get("close_time")) or 0 for m in page]
            if not cursor or not page or (closes and max(closes) < KS_FROM):
                break
    return out


def stage_kalshi(qs: list[dict]) -> None:
    judged = load(J_FILE)
    cache = load(KS_CACHE)
    hits = [q for q in qs if q["pid"] in judged and q["open"]
            and judged[q["pid"]]["kalshi"]["grade"] in ("same", "close")]
    tickers = sorted({judged[q["pid"]]["kalshi"]["ref"] for q in hits} - set(cache))
    print(f"kalshi live check: {len(hits)} questions, {len(tickers)} series to download")
    for n, t in enumerate(tickers, 1):
        cache[t] = kalshi_series_markets(t)
        if n % 10 == 0 or n == len(tickers):
            save(KS_CACHE, cache)
            print(f"series {n}/{len(tickers)}", flush=True)
    # legacy tickers (INX, TNOTE, ...) went quiet when Kalshi moved them to KX-prefixed series
    for t in sorted({judged[q["pid"]]["kalshi"]["ref"] for q in hits}):
        if cache.get(t) or t.startswith("KX"):
            continue
        if "KX" + t not in cache:
            cache["KX" + t] = kalshi_series_markets("KX" + t)
    save(KS_CACHE, cache)
    live = {}
    for q in hits:
        ticker = judged[q["pid"]]["kalshi"]["ref"]
        if not cache.get(ticker) and cache.get("KX" + ticker):
            ticker = "KX" + ticker
        events = defaultdict(float)
        for m in cache.get(ticker, []):
            if live_at(ts(m["o"]), ts(m["c"]), q["open"]):
                events[m["e"]] += m["v"]
        best = max(events.items(), key=lambda x: x[1]) if events else (None, 0.0)
        live[q["pid"]] = {"series": ticker, "events_live": len(events), "event": best[0], "volume": round(best[1])}
    save(K_FILE, live)


# ---------------------------------------------------------------- report
RANK = {"same": 3, "close": 2, "related": 1, "none": 0}


def stage_report(qs: list[dict]) -> None:
    judged = load(J_FILE)
    qs = [q for q in qs if q["pid"] in judged]
    n = len(qs)
    print(f"questions judged: {n}\n")
    print("source       same  close  related   (share of questions)")
    for s in ("polymarket", "manifold", "kalshi"):
        c = Counter(judged[q["pid"]][s]["grade"] for q in qs)
        print(f"{s:<11} {c['same'] / n:5.0%} {c['close'] / n:6.0%} {c['related'] / n:8.0%}")
    best = {q["pid"]: max(judged[q["pid"]].values(), key=lambda v: RANK.get(v["grade"], 0))["grade"] for q in qs}
    c = Counter(best.values())
    print(f"{'any':<11} {c['same'] / n:5.0%} {c['close'] / n:6.0%} {c['related'] / n:8.0%}")
    # real-money markets only (Polymarket + Kalshi)
    real = {q["pid"]: max((judged[q["pid"]][s] for s in ("polymarket", "kalshi")),
                          key=lambda v: RANK.get(v["grade"], 0))["grade"] for q in qs}
    c = Counter(real.values())
    print(f"{'PM+Kalshi':<11} {c['same'] / n:5.0%} {c['close'] / n:6.0%} {c['related'] / n:8.0%}\n")

    live = load(K_FILE)
    if live:
        ks_hit = [q for q in qs if judged[q["pid"]]["kalshi"]["grade"] in ("same", "close")]
        lv = [live.get(q["pid"], {}) for q in ks_hit]
        print("Kalshi same/close checked at the question's open time:")
        print(f"  matched series            {len(ks_hit):>4} ({len(ks_hit) / n:.0%} of all questions)")
        for th, label in ((0, "a market was open"), (1000, "  ... with >=1,000 contracts traded"),
                          (10000, "  ... with >=10,000 contracts traded")):
            k = sum(1 for x in lv if x.get("events_live") and x.get("volume", 0) >= th)
            print(f"  {label:<34}{k:>4} ({k / n:.0%})")
        ok = {q["pid"] for q, x in zip(ks_hit, lv) if x.get("events_live") and x.get("volume", 0) >= 1000}
        mf_ok = {q["pid"] for q in qs if judged[q["pid"]]["manifold"]["grade"] in ("same", "close")}
        print(f"  usable now (Kalshi live >=1,000 or Manifold same/close): {len(ok | mf_ok)} ({len(ok | mf_ok) / n:.0%})\n")

    for key in ("type", "season"):
        groups = defaultdict(list)
        for q in qs:
            groups[q[key]].append(best[q["pid"]])
        print(f"by {key}: same-or-close share (any source)")
        for g, v in sorted(groups.items()):
            k = sum(RANK.get(x, 0) >= 2 for x in v)
            print(f"  {g:<16} {k:>3}/{len(v):<3} {k / len(v):.0%}")
        print()

    print("examples (same):")
    shown = 0
    for q in qs:
        j = judged[q["pid"]]
        hits = [(s, v) for s, v in j.items() if v["grade"] == "same"]
        if hits and shown < 25:
            shown += 1
            s, v = hits[0]
            print(f'  [{q["type"][:3]}] {q["title"][:90]}\n        -> {s}: {v["title"]} ({v["size"]})')


def main() -> None:
    stage = sys.argv[1] if len(sys.argv) > 1 else "report"
    qs = load_questions()
    if stage == "queries":
        asyncio.run(stage_queries(qs))
    elif stage == "search":
        stage_search(qs)
    elif stage == "judge":
        asyncio.run(stage_judge(qs))
    elif stage == "kalshi":
        stage_kalshi(qs)
    else:
        stage_report(qs)


if __name__ == "__main__":
    main()
