"""Quant module: historical-simulation baseline for market-price numeric questions.

Pipeline
  1. An LLM turns the question into a small JSON spec (which series, which statistic, which dates).
  2. Daily history is fetched from free sources (Yahoo chart API, FRED csv) - no keys needed.
  3. Filtered historical simulation: past daily moves are standardised by their EWMA volatility,
     bootstrapped (same days for all series -> keeps correlation and fat tails), rescaled to the
     current volatility (with some volatility uncertainty) and accumulated to the target date.
  4. The statistic (level at a date, max/min over a period, return or return difference) is
     computed on every path -> percentiles.

Only data strictly BEFORE `as_of` is used, so the same code can be backtested without leakage
(analysis/backtest_quant.py).
"""
from __future__ import annotations

import json
import logging
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

import numpy as np
import requests

logger = logging.getLogger(__name__)

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) study9-bot"}
PCTS = [1, 5, 10, 20, 25, 30, 40, 50, 60, 70, 75, 80, 90, 95, 99]

# cheap pre-filter so we only spend an LLM call on plausible questions
MARKET_HINT = re.compile(
    r"(S&P|Nasdaq|Dow Jones|\bDow\b|stock|share price|futures|\bVIX\b|yield|Treasury|exchange rate|"
    r"\bUSD\b|\bEUR\b|\bJPY\b|Brent|\bWTI\b|crude|gold|silver|copper|bitcoin|\bBTC\b|ether|"
    r"spread|close|closing|intraday|price of|returns?\b|index value|market index)",
    re.I,
)

SPEC_PROMPT = """You convert a forecasting question into a JSON spec for a market-data simulator.
Today (data cut-off) is {today}. Respond with ONLY a JSON object, no prose.

Question: {title}
Resolution criteria: {criteria}
Fine print: {fine_print}
Unit: {unit}

Set "applicable": true ONLY if the answer is a value computed from ONE or TWO daily market price/rate series
that is available as daily history (index level, stock price, futures price, FX rate, crypto, government bond
yield, credit spread, VIX). Set false for macro releases (CPI, GDP, jobs), company financials (EPS, revenue),
weekly/monthly statistics, prices of physical goods from surveys, or anything else.

Schema:
{{"applicable": bool,
  "reason": "short",
  "series": {{"source": "yahoo"|"fred", "id": "symbol"}},
  "series2": null | {{"source": "yahoo"|"fred", "id": "symbol"}},   # only for return_diff
  "statistic": "level_at"|"max"|"min"|"return"|"return_diff",
  "intraday": bool,            # max/min use intraday highs/lows (true) or daily closes (false)
  "start": null|"YYYY-MM-DD", # period start (max/min) or return reference date (return measured from the CLOSE of this date)
  "end": "YYYY-MM-DD",        # target date / last day of period / return end date (CLOSE)
  "dynamics": "log"|"diff",   # "diff" for yields, spreads and rates quoted in percent; "log" for prices
  "scale": 1.0                # multiply the series by this to get the question's unit (e.g. 100 if FRED gives a fraction)
}}
{binary}Notes:
- "return" and "return_diff" are reported in PERCENT (e.g. 2.5 means +2.5%). return_diff = return(series) - return(series2).
- For a return over a period "Mar 16 - Mar 27", start = last trading day BEFORE Mar 16 (its close is the base), end = Mar 27.
- If the question says "to the open of day D", use end = the trading day before D.
Symbol hints: S&P 500 ^GSPC; Nasdaq-100 ^NDX; Dow ^DJI; VIX ^VIX; S&P 500 futures ES=F; Nasdaq-100 futures NQ=F;
gold futures GC=F; silver SI=F; copper HG=F; WTI crude futures CL=F; Brent futures BZ=F;
Brent spot (EIA) fred DCOILBRENTEU; WTI spot fred DCOILWTICO; US 10Y yield fred DGS10; 2Y fred DGS2; 30Y fred DGS30;
ICE BofA US High Yield OAS fred BAMLH0A0HYM2; IG OAS fred BAMLC0A0CM; bitcoin BTC-USD; ether ETH-USD;
FX on Yahoo: "JPY=X" is JPY per USD, "EURUSD=X" is USD per EUR; stocks: their ticker (e.g. NVDA, AAPL, MSFT).
"""


# extra schema lines for yes/no questions such as "Will X close above Y on D?"
BINARY_SPEC = """This is a YES/NO question. Add two more keys:
  "threshold": number,         # in the same unit as the statistic (percent for returns)
  "op": ">"|">="|"<"|"<="      # YES if statistic <op> threshold
"Will it touch/exceed Y at any time" = statistic max (or min for falling below). For "will it rise from day A to day B"
use return with threshold 0. Set "applicable": false if YES needs anything else as well.
"""


# ----------------------------------------------------------------------------- data
@dataclass
class Series:
    name: str
    dates: np.ndarray  # datetime64[D]
    close: np.ndarray
    high: np.ndarray
    low: np.ndarray
    meta: dict = field(default_factory=dict)


_CACHE: dict[tuple, Series] = {}


def _to_dt64(d: date) -> np.datetime64:
    return np.datetime64(d.isoformat(), "D")


def fetch_yahoo(symbol: str, end: date, years: int = 4) -> Series:
    key = ("yahoo", symbol, end)
    if key in _CACHE:
        return _CACHE[key]
    p2 = int(datetime(end.year, end.month, end.day, tzinfo=timezone.utc).timestamp())
    p1 = p2 - years * 365 * 86400
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{requests.utils.quote(symbol)}"
    r = requests.get(url, params={"period1": p1, "period2": p2, "interval": "1d"}, headers=UA, timeout=30)
    r.raise_for_status()
    res = r.json()["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    ts = np.array(res["timestamp"], dtype="int64")
    # exchange-local trading date
    off = int(res["meta"].get("gmtoffset", 0))
    d = ((ts + off) // 86400).astype("datetime64[D]")
    c = np.array([np.nan if v is None else v for v in q["close"]], dtype=float)
    h = np.array([np.nan if v is None else v for v in q["high"]], dtype=float)
    lo = np.array([np.nan if v is None else v for v in q["low"]], dtype=float)
    ok = np.isfinite(c) & (c > 0)
    h = np.where(np.isfinite(h), h, c)
    lo = np.where(np.isfinite(lo) & (lo > 0), lo, c)  # Yahoo sometimes sends a low of 0
    s = Series(symbol, d[ok], c[ok], np.maximum(h[ok], c[ok]), np.minimum(lo[ok], c[ok]), dict(res["meta"]))
    s = _dedupe(s)
    _CACHE[key] = s
    return s


def fetch_fred(series_id: str, end: date) -> Series:
    key = ("fred", series_id, end)
    if key in _CACHE:
        return _CACHE[key]
    r = requests.get("https://fred.stlouisfed.org/graph/fredgraph.csv", params={"id": series_id}, headers=UA, timeout=30)
    r.raise_for_status()
    ds, vs = [], []
    for line in r.text.splitlines()[1:]:
        a, _, b = line.partition(",")
        b = b.strip()
        if b and b != ".":
            try:
                vs.append(float(b))
                ds.append(a)
            except ValueError:
                pass
    d = np.array(ds, dtype="datetime64[D]")
    v = np.array(vs, dtype=float)
    s = _dedupe(Series(series_id, d, v, v.copy(), v.copy()))
    _CACHE[key] = s
    return s


def _dedupe(s: Series) -> Series:
    _, idx = np.unique(s.dates[::-1], return_index=True)
    idx = len(s.dates) - 1 - idx  # keep last occurrence
    idx.sort()
    return Series(s.name, s.dates[idx], s.close[idx], s.high[idx], s.low[idx], s.meta)


def fetch(src: dict, as_of: date) -> Series:
    """History strictly before as_of (and the full series for realised values when as_of is in the past)."""
    source, sid = src["source"].lower(), src["id"]
    s = fetch_yahoo(sid, as_of + timedelta(days=400)) if source == "yahoo" else fetch_fred(sid, as_of)
    return s


def cut(s: Series, before: date) -> Series:
    m = s.dates < _to_dt64(before)
    return Series(s.name, s.dates[m], s.close[m], s.high[m], s.low[m], s.meta)


# ----------------------------------------------------------------------------- simulation
def _ewma_vol(x: np.ndarray, lam: float = 0.94) -> np.ndarray:
    """vol[t] = EWMA vol using data up to t-1 (no look-ahead)."""
    v = np.empty_like(x)
    var = np.nanvar(x[: min(len(x), 60)]) or 1e-8
    for t in range(len(x)):
        v[t] = math.sqrt(var)
        var = lam * var + (1 - lam) * x[t] ** 2
    return np.maximum(v, 1e-8), math.sqrt(var)


def _moves(s: Series, dynamics: str):
    if dynamics == "diff":
        r = np.diff(s.close)
        hx = np.zeros_like(r)
        lx = np.zeros_like(r)
    else:
        lc = np.log(s.close)
        r = np.diff(lc)
        hx = np.log(s.high[1:]) - lc[1:]  # >= 0
        lx = np.log(s.low[1:]) - lc[1:]  # <= 0
    return r, hx, lx


def business_days(a: date, b: date) -> np.ndarray:
    """Business days d with a <= d <= b."""
    if b < a:
        return np.array([], dtype="datetime64[D]")
    days = np.arange(_to_dt64(a), _to_dt64(b) + 1, dtype="datetime64[D]")
    return days[np.is_busday(days)]


def trading_days(dates: np.ndarray, a: date, b: date) -> np.ndarray:
    """Future days on which this series moves: every day for crypto (it has weekend prices), else business days."""
    if len(dates) and np.mean(~np.is_busday(dates[-60:])) > 0.1 and b >= a:
        return np.arange(_to_dt64(a), _to_dt64(b) + 1, dtype="datetime64[D]")
    return business_days(a, b)


# Pull back to the 3-year median, per trading day (log scale). Only the VIX: picked on 2020-2023, checked on
# 2024-2026 (analysis/practice_quant_fix.py). Prices, FX and yields stay a random walk.
MEAN_REVERSION = {"^VIX": 0.03}


@dataclass
class QuantResult:
    percentiles: dict
    last_value: float
    last_date: str
    sigma_daily: float
    n_steps: int
    note: str
    samples: np.ndarray | None = None
    prob_yes: float | None = None  # yes/no questions only

    def as_text(self, spec: dict) -> str:
        unit = "% (percent)" if spec["statistic"] in ("return", "return_diff") else "(question units)"
        ps = ", ".join(f"p{k}={_fmt(v)}" for k, v in self.percentiles.items())
        s2 = f" minus {spec['series2']['id']}" if spec.get("series2") else ""
        return (
            f"Statistic: {spec['statistic']} of {spec['series']['id']}{s2} "
            f"(start={spec.get('start')}, end={spec['end']}, intraday={spec.get('intraday', False)}) {unit}\n"
            f"Latest data point: {_fmt(self.last_value)} on {self.last_date}. "
            f"Trading days simulated: {self.n_steps}. Current daily vol: {self.sigma_daily:.4g} ({'abs' if spec.get('dynamics')=='diff' else 'log'}).\n"
            f"Percentiles: {ps}\n"
            + (f"Simulated probability of YES (statistic {spec['op']} {spec['threshold']}): {self.prob_yes:.1%}\n"
               if self.prob_yes is not None else "")
            + self.note
        )


def _fmt(v: float) -> str:
    a = abs(v)
    if a >= 1000:
        return f"{v:,.1f}"
    if a >= 10:
        return f"{v:.2f}"
    return f"{v:.4g}"


def simulate(spec: dict, as_of: date, n: int = 20000, seed: int = 7, window: int = 750) -> QuantResult:
    rng = np.random.default_rng(seed)
    stat = spec["statistic"]
    dyn = spec.get("dynamics", "log")
    scale = float(spec.get("scale") or 1.0)
    end = date.fromisoformat(spec["end"])
    start = date.fromisoformat(spec["start"]) if spec.get("start") else None

    full = [fetch(spec["series"], as_of)]
    if stat == "return_diff":
        full.append(fetch(spec["series2"], as_of))
    hist = [cut(s, as_of) for s in full]
    for h in hist:
        if len(h.close) < 120:
            raise ValueError(f"not enough history for {h.name} ({len(h.close)} points)")

    # align series on common dates for a joint bootstrap
    common = hist[0].dates
    for h in hist[1:]:
        common = np.intersect1d(common, h.dates)
    aligned = []
    for h in hist:
        m = np.isin(h.dates, common)
        aligned.append(Series(h.name, h.dates[m], h.close[m], h.high[m], h.low[m]))
    aligned = [Series(a.name, a.dates[-window - 1 :], a.close[-window - 1 :], a.high[-window - 1 :], a.low[-window - 1 :]) for a in aligned]

    zs, hxs, lxs, sig_now = [], [], [], []
    for a in aligned:
        r, hx, lx = _moves(a, dyn)
        vol, ewma_now = _ewma_vol(r)
        long_run = float(np.std(r[-250:]))
        w = 0.6 if len(business_days(as_of, end)) <= 15 else 0.35  # practice run 2026-12-24: near-optimal
        sig_now.append(math.sqrt(w * ewma_now**2 + (1 - w) * long_run**2))
        z = r / vol
        zs.append(z - z.mean())  # no drift: future moves are centred (martingale)
        hxs.append(hx / vol)
        lxs.append(lx / vol)

    steps = trading_days(aligned[0].dates, as_of, end)
    K = len(steps)
    idx = rng.integers(0, len(zs[0]), size=(n, max(K, 1)))
    vol_mult = np.exp(rng.normal(0, 0.2, size=(n, 1)))  # volatility-regime uncertainty

    def path(i):
        last = hist[i].close[-1]
        if K == 0:
            return np.full((n, 1), last), np.full((n, 1), last), np.full((n, 1), last)
        z = zs[i][idx[:, :K]] * sig_now[i] * vol_mult
        if dyn == "diff":
            lv = last + np.cumsum(z, axis=1)
            return lv, lv, lv
        lp = math.log(last) + np.cumsum(z, axis=1)
        theta = MEAN_REVERSION.get(hist[i].name, 0.0)
        if theta:
            mu = float(np.median(np.log(aligned[i].close)))
            gap = np.full(n, math.log(last) - mu)
            for t in range(K):
                gap = gap * (1 - theta) + z[:, t]
                lp[:, t] = mu + gap
        hi = lp + hxs[i][idx[:, :K]] * sig_now[i] * vol_mult
        lo = lp + lxs[i][idx[:, :K]] * sig_now[i] * vol_mult
        return np.exp(lp), np.exp(hi), np.exp(lo)

    def realised(i, a: date, b: date, kind: str):
        s = full[i]
        m = (s.dates >= _to_dt64(a)) & (s.dates <= _to_dt64(b)) & (s.dates < _to_dt64(as_of))
        arr = {"close": s.close, "high": s.high, "low": s.low}[kind][m]
        return arr

    def value_at(i, d: date, closes):
        """close on trading day d (realised if before as_of, else simulated column)."""
        if _to_dt64(d) < _to_dt64(as_of):
            s = full[i]
            m = s.dates <= _to_dt64(d)
            return np.full(n, s.close[m][-1])
        j = np.searchsorted(steps, _to_dt64(d), side="right") - 1
        j = max(j, 0)
        return closes[:, j]

    note = ""
    if stat == "level_at":
        closes, _, _ = path(0)
        if end < as_of:
            out = value_at(0, end, closes)
        else:
            out = closes[:, -1]
    elif stat in ("max", "min"):
        closes, highs, lows = path(0)
        a = start or as_of
        fut = steps >= _to_dt64(max(a, as_of))
        kind = ("high" if stat == "max" else "low") if spec.get("intraday") else "close"
        sim = {"close": closes, "high": highs, "low": lows}[kind][:, fut] if K else np.empty((n, 0))
        past = realised(0, a, end, kind)
        if stat == "max":
            out = np.max(sim, axis=1) if sim.shape[1] else np.full(n, -np.inf)
            if len(past):
                out = np.maximum(out, past.max())
                note = f"Already realised in period: max so far {_fmt(past.max())}."
        else:
            out = np.min(sim, axis=1) if sim.shape[1] else np.full(n, np.inf)
            if len(past):
                out = np.minimum(out, past.min())
                note = f"Already realised in period: min so far {_fmt(past.min())}."
    elif stat in ("return", "return_diff"):
        if not start:
            raise ValueError("return needs a start date")
        rets = []
        for i in range(len(full)):
            closes, _, _ = path(i)
            p0 = value_at(i, start, closes)
            p1 = value_at(i, end, closes)
            rets.append((p1 / p0 - 1) * 100)
        out = rets[0] - rets[1] if stat == "return_diff" else rets[0]
    else:
        raise ValueError(f"unknown statistic {stat}")

    out = out * scale
    pct = {p: float(np.percentile(out, p)) for p in PCTS}
    return QuantResult(
        percentiles=pct,
        last_value=float(hist[0].close[-1] * scale),
        last_date=str(hist[0].dates[-1]),
        sigma_daily=sig_now[0],
        n_steps=K,
        note=note or "Method: filtered historical simulation (bootstrapped past daily moves, rescaled to current volatility).",
        samples=out,
    )


# ----------------------------------------------------------------------------- spec via LLM
def parse_json(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("no JSON in LLM output")
    raw = re.sub(r"#.*", "", m.group(0))  # tolerate copied schema comments
    return json.loads(raw)


def validate_spec(spec: dict) -> dict:
    if not spec.get("applicable"):
        raise ValueError(f"not applicable: {spec.get('reason')}")
    if spec.get("statistic") not in ("level_at", "max", "min", "return", "return_diff"):
        raise ValueError(f"bad statistic {spec.get('statistic')}")
    date.fromisoformat(spec["end"])
    if spec.get("start"):
        date.fromisoformat(spec["start"])
    if spec["statistic"] == "return_diff" and not spec.get("series2"):
        raise ValueError("return_diff without series2")
    if spec.get("dynamics") not in ("log", "diff"):
        spec["dynamics"] = "log"
    return spec


async def build_spec(llm, title: str, criteria: str, fine_print: str, unit: str, today: date,
                     binary: bool = False) -> dict:
    prompt = SPEC_PROMPT.format(
        today=today.isoformat(), title=title, criteria=(criteria or "(none)")[:3000],
        fine_print=(fine_print or "(none)")[:2000], unit=unit or "(none)",
        binary=BINARY_SPEC if binary else "",
    )
    out = await llm.invoke(prompt)
    spec = validate_spec(parse_json(out))
    if binary:
        spec["threshold"] = float(spec["threshold"])
        if spec.get("op") not in (">", ">=", "<", "<="):
            raise ValueError(f"bad op {spec.get('op')}")
    return spec


def prob_yes(samples: np.ndarray, op: str, threshold: float) -> float:
    hit = {">": samples > threshold, ">=": samples >= threshold, "<": samples < threshold, "<=": samples <= threshold}[op]
    return float(np.clip(hit.mean(), 0.01, 0.99))


async def run_quant(llm, question, today: date | None = None, binary: bool = False):
    """Return (spec, QuantResult) for a market question, or None if not applicable / failed."""
    title = question.question_text or ""
    text = " ".join([title, getattr(question, "resolution_criteria", "") or ""])
    if not MARKET_HINT.search(text):
        return None
    today = today or datetime.now(timezone.utc).date()
    try:
        spec = await build_spec(
            llm, title, getattr(question, "resolution_criteria", ""), getattr(question, "fine_print", ""),
            getattr(question, "unit_of_measure", ""), today, binary,
        )
        res = simulate(spec, today)
        if binary:
            med, y = res.percentiles[50], spec["threshold"]
            if spec["statistic"] in ("level_at", "max", "min") and not 0.2 < (y / med if med else 0) < 5:
                raise ValueError(f"threshold {y} far from current level {med:.4g}: unit or series mismatch")
            res.prob_yes = prob_yes(res.samples, spec["op"], y)
    except Exception as e:
        logger.info(f"Quant module skipped for {getattr(question, 'page_url', '')}: {str(e)[:200]}")
        return None
    lb, ub = getattr(question, "lower_bound", None), getattr(question, "upper_bound", None)
    if isinstance(lb, (int, float)) and isinstance(ub, (int, float)) and ub > lb:
        inside = float(np.mean((res.samples >= lb - 0.25 * (ub - lb)) & (res.samples <= ub + 0.25 * (ub - lb))))
        if inside < 0.2:  # most likely a unit/series mismatch - do not mislead the forecasters
            logger.warning(f"Quant result far outside question range ({inside:.0%} near range) - discarded")
            return None
    logger.info(f"Quant module used for {getattr(question, 'page_url', '')}: {spec['series']['id']} {spec['statistic']}")
    return spec, res


def blend_cdf(x_axis, llm_cdf, samples, open_lower: bool, open_upper: bool, weight: float, min_step: float = 6e-5):
    """Mixture CDF: (1-w) * LLM cdf + w * quant ECDF, on the question's x axis, respecting closed bounds."""
    x = np.asarray(x_axis, dtype=float)
    q = np.searchsorted(np.sort(samples), x, side="right") / len(samples)
    if not open_lower:
        q = q - q[0]
    if not open_upper:
        q = q / q[-1] if q[-1] > 0 else q
    q = np.clip(q, 0, 1)
    mix = (1 - weight) * np.asarray(llm_cdf, dtype=float) + weight * q
    # keep the strictly-increasing requirement of Metaculus
    for i in range(1, len(mix)):
        mix[i] = max(mix[i], mix[i - 1] + min_step)
    if not open_upper and mix[-1] != 1.0:
        lo = mix[0]
        mix = lo + (mix - lo) * (1.0 - lo) / (mix[-1] - lo)
    return mix.tolist()


if __name__ == "__main__":  # data-source self test (no LLM, no keys): python quant.py
    today = datetime.now(timezone.utc).date()
    for src in ({"source": "yahoo", "id": "^GSPC"}, {"source": "yahoo", "id": "^VIX"}, {"source": "fred", "id": "DGS10"},
                {"source": "fred", "id": "BAMLH0A0HYM2"}):
        try:
            s = cut(fetch(src, today), today + timedelta(days=1))
            print(f"OK   {src['source']:5s} {src['id']:14s} {len(s.close)} points, last {s.close[-1]:.4g} on {s.dates[-1]}")
        except Exception as e:
            print(f"FAIL {src['source']:5s} {src['id']:14s} {str(e)[:150]}")
