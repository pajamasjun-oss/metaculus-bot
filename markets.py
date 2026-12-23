"""Prediction-market lookup: live prices on Kalshi and Manifold for the question being forecast.

Why: about 1 in 5 past bot questions had a usable market open when the question opened
(docs/analysis-2026-12-22.md section 11). Market prices are other people's forecasts, which the
tournament rules allow bots to use ("publicly available forecasts on questions found on other
platforms").

Steps for one question
  1. A cheap LLM writes 3 short search queries.
  2. Manifold: public search API, open markets only.
     Kalshi: the series list (about 3 MB, kept for a day) is matched locally against the queries,
     then the open events of the best series are fetched with their markets.
  3. The same LLM keeps only candidates on the same event ("same") or nearly so ("close").
  4. Their prices are written as text for the research report. Nothing is blended into the
     submitted numbers: whether that helps is to be checked on results first.

Polymarket is not used: it is blocked in South Korea (KCSC order, 2026-08-18). Never try to get
around that block.

Self test (needs OPENROUTER_API_KEY in .env):  python markets.py ["question title" ...]
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import requests

logger = logging.getLogger(__name__)

KALSHI = "https://api.elections.kalshi.com/trade-api/v2"
MANIFOLD = "https://api.manifold.markets/v0"
SERIES_FILE = Path(os.getenv("MARKETS_CACHE_DIR", "data")) / "kalshi_series_live.json"
SERIES_MAX_AGE = 24 * 3600  # new Kalshi series appear every day; a day-old list is fine
PACE = {"ks": 0.3, "mf": 0.2}  # seconds between requests to the same site (Kalshi answers 429 when rushed)
SERIES_SHORTLIST = 40  # word-matched Kalshi series shown to the LLM
MAX_KALSHI_SERIES = 8  # series the LLM may open (their open events are fetched)
MAX_KALSHI_EVENTS = 10  # open events shown to the LLM that picks the matches
MAX_LINES = 25  # market lines shown per event

_session = requests.Session()
_session.headers["User-Agent"] = "study9-bot/0.1 (Metaculus forecasting bot; reads public market data)"
_pace_locks = {site: threading.Lock() for site in PACE}
_index_lock = threading.Lock()
_last: dict[str, float] = {}
_index: "SeriesIndex | None" = None


def _get(site: str, url: str, **params):
    for attempt in range(3):
        with _pace_locks[site]:
            wait = PACE[site] - (time.time() - _last.get(site, 0))
            if wait > 0:
                time.sleep(wait)
            _last[site] = time.time()
        try:
            r = _session.get(url, params=params, timeout=30)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 404:
                return None
            logger.info(f"markets: {site} HTTP {r.status_code}")
            if r.status_code == 429:
                time.sleep(5 * (attempt + 1))
                continue
        except (requests.RequestException, ValueError) as e:
            logger.info(f"markets: {site} {type(e).__name__}")
        time.sleep(1 + attempt)
    return None


def _ts(s) -> float | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _day(t: float | None) -> str:
    if not t:
        return "?"
    try:
        return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d")
    except (OSError, OverflowError, ValueError):  # Manifold "never closes" dates
        return "far future"


def _f(x) -> float | None:
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _parse_json(text: str):
    m = re.search(r"\{.*\}", text or "", re.S)
    return json.loads(m.group(0)) if m else None


# ---------------------------------------------------------------- Kalshi series index
TOKEN = re.compile(r"[a-z0-9]+")
STOP = set("the a an of in on at for to by will be is are what which who how many much and or vs with from "
           "than more less over under after before during this that".split())


def toks(s: str) -> set[str]:
    return {w for w in TOKEN.findall((s or "").lower()) if w not in STOP and len(w) > 1}


class SeriesIndex:
    """Word match of search queries against Kalshi series titles, tags and tickers (IDF-weighted)."""

    def __init__(self, series: list[dict]):
        tickers = {s.get("ticker") for s in series}
        # Kalshi re-ticketed most series with a KX prefix (CPI -> KXCPI); the old ones are inactive
        self.series = [s for s in series if "test" not in (s.get("title") or "").lower().split()
                       and not (not str(s.get("ticker")).startswith("KX") and "KX" + str(s.get("ticker")) in tickers)]
        # the ticker without the KX prefix adds short names such as FED, CPI, GDP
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

    def match(self, queries: list[str], k: int = 12) -> list[dict]:
        """Best k series for all queries together and for each query, merged in that order."""
        seen, out = set(), []
        for q in [" ".join(queries)] + list(queries):
            for _, s in self._top(q, k):
                if s.get("ticker") not in seen:
                    seen.add(s.get("ticker"))
                    out.append(s)
        return out


def _load_series() -> list[dict]:
    fresh = SERIES_FILE.exists() and time.time() - SERIES_FILE.stat().st_mtime < SERIES_MAX_AGE
    if not fresh:
        d = _get("ks", KALSHI + "/series")
        if d and d.get("series"):
            keep = ("ticker", "title", "tags", "category", "frequency")
            series = [{k: s.get(k) for k in keep} for s in d["series"]]
            try:
                SERIES_FILE.parent.mkdir(parents=True, exist_ok=True)
                tmp = SERIES_FILE.with_suffix(".tmp")
                tmp.write_text(json.dumps(series), encoding="utf-8")
                tmp.replace(SERIES_FILE)
            except OSError as e:
                logger.info(f"markets: could not cache the Kalshi series list ({type(e).__name__})")
            return series
        logger.info("markets: Kalshi series list download failed; using the old copy if any")
    if SERIES_FILE.exists():
        return json.loads(SERIES_FILE.read_text(encoding="utf-8"))
    return []


def _get_index() -> SeriesIndex:
    global _index
    with _index_lock:  # several questions run at once: download the list only once per run
        if _index is None:
            _index = SeriesIndex(_load_series())
        return _index


# ---------------------------------------------------------------- candidates
def _event_time(e: dict) -> float | None:
    t = _ts(e.get("strike_date"))
    if t:
        return t
    closes = [_ts(m.get("close_time")) for m in e.get("markets") or []]
    closes = [c for c in closes if c]
    return max(closes) if closes else None


def _open_events(ticker: str) -> list[dict]:
    d = _get("ks", KALSHI + "/events", series_ticker=ticker, status="open", with_nested_markets="true", limit=200)
    return [e for e in (d or {}).get("events") or []
            if any(m.get("status") in ("active", None) for m in e.get("markets") or [])]


def kalshi_candidates(series: list[dict], queries: list[str], resolve_ts: float | None) -> list[dict]:
    """Open events of the chosen series, those whose titles fit the queries first."""
    with ThreadPoolExecutor(2) as pool:
        per_series = list(pool.map(lambda s: _open_events(s["ticker"]), series))
    qtok = toks(" ".join(queries))

    def words(e):
        return len(qtok & toks(f'{e.get("title", "")} {e.get("sub_title", "")}'))

    def gap(e):  # a series can have one open event per date: prefer the question's date
        t = _event_time(e)
        return abs(t - resolve_ts) if (t and resolve_ts) else 1e12

    ranked = []
    for order, (s, events) in enumerate(zip(series, per_series)):
        for e in sorted(events, key=lambda e: (-words(e), gap(e)))[:3]:
            ranked.append(((-words(e), order), s, e))
    ranked.sort(key=lambda x: x[0])
    out = []
    for _, s, e in ranked[:MAX_KALSHI_EVENTS]:
        mk = [m for m in e["markets"] if m.get("status") in ("active", None)]
        out.append(dict(
            src="ks", series=s.get("ticker"), event=e.get("event_ticker"), title=e.get("title") or "",
            sub=e.get("sub_title") or "", close=_event_time(e), markets=mk,
            volume=sum(_f(m.get("volume_fp")) or 0 for m in mk),
            exclusive=bool(e.get("mutually_exclusive")),
        ))
    return out


MF_KINDS = ("BINARY", "MULTIPLE_CHOICE", "PSEUDO_NUMERIC")


def manifold_candidates(queries: list[str]) -> list[dict]:
    found: dict[str, dict] = {}
    for q in queries[:3]:
        for m in _get("mf", MANIFOLD + "/search-markets", term=q, limit=8, filter="open") or []:
            if m.get("outcomeType") not in MF_KINDS or m.get("id") in found:
                continue
            found[m["id"]] = dict(
                src="mf", id=m["id"], title=m.get("question") or "", kind=m["outcomeType"],
                prob=_f(m.get("probability")), traders=m.get("uniqueBettorCount") or 0,
                close=(m.get("closeTime") or 0) / 1000 or None, url=m.get("url"),
            )
    return list(found.values())[:12]


# ---------------------------------------------------------------- LLM steps
QUERY_PROMPT = """Write 3 different short search queries (2-5 words each) that would find a prediction market
on Kalshi or Manifold about the same event as this forecasting question.
Use the key names and the event or quantity (e.g. "Fed rate decision January", "CPI inflation December",
"Best Picture Oscars", "Bitcoin price end of January"). Query 2 is broader than query 1.
Query 3 uses other words (synonyms, the underlying quantity or contest). Avoid dates unless they define the event.

Question: {title}

Return JSON only: {{"queries": ["query 1", "query 2", "query 3"]}}"""

SERIES_PROMPT = """Which of these Kalshi market series could hold a market on the same event or quantity as this
forecasting question? Series titles are short; the ticker often says more (KXCPIYOY = CPI year-on-year,
KXFEDDECISION = Fed meeting decision, KXBTCD = Bitcoin daily price).

Question: {title}
Resolves around: {resolve}

Series (ticker: title [category, frequency]):
{series}

Return JSON only: {{"tickers": ["...", "..."]}} with at most {k}, most likely first, or [] if none fits."""

JUDGE_PROMPT = """You match a forecasting question to live prediction markets.

QUESTION: {title}
Type: {qtype}{extra}
Resolves around: {resolve}. Today: {today}.
Resolution criteria (start): {criteria}

CANDIDATE MARKETS (all open now):
{cands}

Keep only markets whose price tells us about the answer:
- same: the same event with essentially the same resolution condition, or the answer can be read from the
  market (a threshold or bracket ladder on the same quantity and date, or the same multi-outcome contest)
- close: the same event or quantity but a different threshold, date or wording; still strongly informative
Ignore markets that are only on the same topic. Keep at most 3, best first. Keeping none is fine.
Return JSON only: {{"picks": [{{"id": "K1", "grade": "same", "diff": "max 15 words: how the market differs from the question, or 'none'"}}]}}"""


def _qtype(question) -> str:
    name = type(question).__name__
    return {"BinaryQuestion": "binary (yes/no)", "NumericQuestion": "numeric", "DiscreteQuestion": "discrete count",
            "MultipleChoiceQuestion": "multiple choice", "DateQuestion": "date"}.get(name, name)


def _extra(question) -> str:
    opts = getattr(question, "options", None)
    if opts:
        return "; options: " + " | ".join(str(o) for o in opts[:15])
    lb, ub = getattr(question, "lower_bound", None), getattr(question, "upper_bound", None)
    if lb is not None and ub is not None:
        unit = getattr(question, "unit_of_measure", "") or ""
        return f"; range {lb} to {ub} {unit}".rstrip()
    return ""


def _resolve_ts(question) -> float | None:
    t = getattr(question, "scheduled_resolution_time", None) or getattr(question, "close_time", None)
    return t.timestamp() if t else None


async def _pick_series(llm, question, queries: list[str]) -> list[dict]:
    shortlist = (await asyncio.to_thread(lambda: _get_index().match(queries)))[:SERIES_SHORTLIST]
    if not shortlist:
        return []
    listing = "\n".join(f'{s["ticker"]}: {s.get("title")} [{s.get("category")}, {s.get("frequency")}]'
                         for s in shortlist)
    out = await llm.invoke(SERIES_PROMPT.format(title=question.question_text, resolve=_day(_resolve_ts(question)),
                                                series=listing, k=MAX_KALSHI_SERIES))
    by_ticker = {s["ticker"]: s for s in shortlist}
    picked = [by_ticker[t] for t in (_parse_json(out) or {}).get("tickers") or [] if t in by_ticker]
    return list({s["ticker"]: s for s in picked}.values())[:MAX_KALSHI_SERIES]


async def _kalshi(llm, question, queries: list[str]) -> list[dict]:
    series = await _pick_series(llm, question, queries)
    if not series:
        return []
    return await asyncio.to_thread(kalshi_candidates, series, queries, _resolve_ts(question))


def _describe(cands: list[dict]) -> tuple[str, dict]:
    lines, ids = [], {}
    for i, c in enumerate([c for c in cands if c["src"] == "ks"], 1):
        ids[f"K{i}"] = c
        sample = "; ".join(m.get("yes_sub_title") or m.get("subtitle") or "" for m in c["markets"][:4])
        lines.append(f'[K{i}] Kalshi event "{c["title"]}" ({c["sub"]}), ends {_day(c["close"])}, '
                     f'{len(c["markets"])} markets, volume {c["volume"]:,.0f} contracts; e.g. {sample}')
    for i, c in enumerate([c for c in cands if c["src"] == "mf"], 1):
        ids[f"M{i}"] = c
        p = f", {c['prob']:.0%} yes" if c["kind"] == "BINARY" and c["prob"] is not None else ""
        lines.append(f'[M{i}] Manifold "{c["title"]}" ({c["kind"].lower()}{p}), {c["traders"]} traders, '
                     f'closes {_day(c["close"])}')
    return "\n".join(lines), ids


# ---------------------------------------------------------------- formatting
def _kalshi_price(m: dict) -> float | None:
    bid, ask, last = _f(m.get("yes_bid_dollars")), _f(m.get("yes_ask_dollars")), _f(m.get("last_price_dollars"))
    if bid is not None and ask is not None and 0 < ask and ask - bid <= 0.10:
        return (bid + ask) / 2
    return last if last else None


def _cents(x: float) -> str:
    return f"{x * 100:.1f}".rstrip("0").rstrip(".")


def _pct(p: float) -> str:
    return f"{p * 100:.1f}%" if p < 0.1 or p > 0.9 else f"{p * 100:.0f}%"


def _strike(m: dict) -> tuple[float, float]:
    lo, hi = _f(m.get("floor_strike")), _f(m.get("cap_strike"))
    return (lo if lo is not None else -1e18, hi if hi is not None else 1e18)


def _diff(grade: str, diff: str) -> str:
    # only for "close" matches: for "same" the note adds nothing and a cheap model may garble it
    return f" Difference from the question: {diff}." if grade == "close" and diff and diff.lower() != "none" else ""


def format_kalshi(c: dict, grade: str, diff: str) -> str:
    rows = []
    for m in c["markets"]:
        p = _kalshi_price(m)
        if p is None:
            continue
        rows.append((m, p, _f(m.get("volume_fp")) or 0))
    ladder = any(_f(m.get("floor_strike")) is not None or _f(m.get("cap_strike")) is not None for m, _, _ in rows)
    if ladder:
        rows.sort(key=lambda r: _strike(r[0]))
        # drop the settled-looking ends of a threshold ladder, keeping one row on each side
        live = [i for i, r in enumerate(rows) if 0.015 < r[1] < 0.985]
        if live:
            rows = rows[max(live[0] - 1, 0): live[-1] + 2]
    else:
        rows.sort(key=lambda r: -r[1])
    if len(rows) > MAX_LINES:  # drop the settled-looking tails first, then the least traded
        mid = [r for r in rows if 0.01 < r[1] < 0.99]
        rows = mid if 0 < len(mid) <= MAX_LINES else sorted(mid or rows, key=lambda r: -r[2])[:MAX_LINES]
        if ladder:
            rows.sort(key=lambda r: _strike(r[0]))
        else:
            rows.sort(key=lambda r: -r[1])
    lines = [f'### Kalshi (real money): "{c["title"]}" ({c["sub"]}) - match: {grade}',
             f'Ends {_day(c["close"])}. Volume {c["volume"]:,.0f} contracts.{_diff(grade, diff)}']
    rule = (c["markets"][0].get("rules_primary") or "").strip() if c["markets"] else ""
    if rule:
        lines.append(f"Rule of the first market: {rule[:350]}")
    if c["exclusive"]:
        lines.append("Outcomes are mutually exclusive (prices should sum to about 100%).")
    for m, p, v in rows:
        name = m.get("yes_sub_title") or m.get("subtitle") or m.get("ticker")
        bid, ask = _f(m.get("yes_bid_dollars")), _f(m.get("yes_ask_dollars"))
        quote = f"bid {_cents(bid)} / ask {_cents(ask)}" if bid is not None and ask is not None else "no quote"
        lines.append(f"- {name}: {_pct(p)} ({quote}, volume {v:,.0f})")
    if not rows:
        lines.append("- (no usable prices right now)")
    return "\n".join(lines)


def format_manifold(c: dict, grade: str, diff: str) -> str:
    head = (f'### Manifold (play money): "{c["title"]}" - match: {grade}\n'
            f'{c["traders"]} traders, closes {_day(c["close"])}.{_diff(grade, diff)} {c["url"]}')
    if c["kind"] == "BINARY":
        return head + (f"\n- YES: {_pct(c['prob'])}" if c["prob"] is not None else "")
    full = _get("mf", f"{MANIFOLD}/market/{c['id']}") or {}
    if c["kind"] == "MULTIPLE_CHOICE":
        ans = sorted(((a.get("text") or "?", _f(a.get("probability")) or 0) for a in full.get("answers") or []),
                     key=lambda a: -a[1])[:15]
        note = "" if full.get("shouldAnswersSumToOne", True) else \
            "\nEach answer is its own yes/no market, so they need not sum to 100%."
        return head + note + "".join(f"\n- {t}: {_pct(p)}" for t, p in ans)
    value = _f(full.get("value"))
    if value is None:
        lo, hi, p = _f(full.get("min")), _f(full.get("max")), _f(full.get("probability"))
        if None not in (lo, hi, p):
            value = lo * (hi / lo) ** p if full.get("isLogScale") and lo > 0 else lo + p * (hi - lo)
    return head + (f"\n- Market estimate: {value:,.4g} (range {full.get('min')} to {full.get('max')})"
                   if value is not None else "")


GUIDE = """How to use these prices: a liquid real-money market on the same event is usually better calibrated than
a single forecaster, so start from it and move away only for a clear reason: a different threshold, date or
resolution rule, or news newer than the price. Thin markets (low volume, few traders) and play-money markets
are weaker evidence. Prices near 0% or 100% slightly overstate long shots. Check that each market's dates and
rules really match this question before relying on it."""


async def lookup(llm, question, sources: tuple[str, ...] = ("kalshi", "manifold")) -> str | None:
    """Research text with live prices of matching markets, or None when nothing matches."""
    title = question.question_text or ""
    out = await llm.invoke(QUERY_PROMPT.format(title=title))
    queries = [str(q) for q in ((_parse_json(out) or {}).get("queries") or []) if str(q).strip()][:3]
    if not queries:
        return None
    resolve = _resolve_ts(question)
    jobs = []
    if "kalshi" in sources:
        jobs.append(_kalshi(llm, question, queries))
    if "manifold" in sources:
        jobs.append(asyncio.to_thread(manifold_candidates, queries))
    found = await asyncio.gather(*jobs, return_exceptions=True)
    cands = []
    for f in found:
        if isinstance(f, BaseException):
            logger.info(f"markets: search error {type(f).__name__}: {str(f)[:150]}")
        else:
            cands += f
    if not cands:
        return None
    text, ids = _describe(cands)
    prompt = JUDGE_PROMPT.format(
        title=title, qtype=_qtype(question), extra=_extra(question), resolve=_day(resolve),
        today=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        criteria=(getattr(question, "resolution_criteria", "") or "(none)")[:800], cands=text,
    )
    picks = (_parse_json(await llm.invoke(prompt)) or {}).get("picks") or []
    blocks, used = [], set()
    for p in picks[:3]:
        if not isinstance(p, dict):
            continue
        key, grade = p.get("id"), str(p.get("grade") or "").lower()
        c = ids.get(key)
        if c is None or key in used or grade not in ("same", "close"):
            continue
        used.add(key)
        fmt = format_kalshi if c["src"] == "ks" else format_manifold
        blocks.append(await asyncio.to_thread(fmt, c, grade, str(p.get("diff") or "").strip().rstrip(".")))
    if not blocks:
        return None
    logger.info(f"markets: {getattr(question, 'page_url', '')} -> {', '.join(sorted(used))} "
                f"(queries: {'; '.join(queries)})")
    return ("## Prediction markets (live prices at forecast time)\n"
            "Found by an automatic search of Kalshi and Manifold. A price is the market's probability that "
            "the market's own YES happens.\n\n" + "\n\n".join(blocks) + "\n\n" + GUIDE)


# ---------------------------------------------------------------- self test
SAMPLES = [  # hypothetical questions written for this test (not tournament questions)
    ("What will be the US CPI year-over-year inflation rate for December 2026?", "NumericQuestion", "2027-01-13"),
    ("Will the Federal Reserve lower the federal funds target range at its January 2027 meeting?",
     "BinaryQuestion", "2027-01-27"),
    ("Which film will win Best Picture at the 2027 Academy Awards?", "MultipleChoiceQuestion", "2027-03-15"),
    ("Will Bitcoin close above $100,000 on January 31, 2027?", "BinaryQuestion", "2027-01-31"),
    ("How many named storms will form in the 2027 Atlantic hurricane season?", "NumericQuestion", "2027-12-01"),
    ("Will the city council of Tromso approve a new public library budget before March 2027?", "BinaryQuestion",
     "2027-03-01"),
]


def _main() -> None:
    import sys
    from types import SimpleNamespace

    import dotenv

    sys.stdout.reconfigure(encoding="utf-8")
    dotenv.load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    from forecasting_tools import GeneralLlm

    llm = GeneralLlm(os.getenv("MARKETS_MODEL") or "openrouter/anthropic/claude-haiku-5.5",
                     temperature=0, timeout=90, allowed_tries=2)
    titles = [(t, "BinaryQuestion", None) for t in sys.argv[1:]] or SAMPLES

    async def go():
        for title, kind, resolve in titles:
            q = type(kind, (), {})()  # class name drives the question-type label
            q.__dict__.update(vars(SimpleNamespace(
                question_text=title, resolution_criteria="", page_url="(self test)",
                scheduled_resolution_time=datetime.fromisoformat(resolve + "T00:00:00+00:00") if resolve else None)))
            t0 = time.time()
            res = await lookup(llm, q)
            print(f"\n=== {title}  ({time.time() - t0:.0f}s)\n{res or '(no matching market)'}")

    asyncio.run(go())


if __name__ == "__main__":
    _main()
