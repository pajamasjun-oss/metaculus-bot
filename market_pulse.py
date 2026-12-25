"""Likely ranges for the market questions that come back every quarter in Metaculus' Market Pulse Challenge.

A reference for a person who enters the contest: it prints ranges from past daily moves, it submits nothing.
  python market_pulse.py                      the current or next two-week period
  python market_pulse.py 2027-01-04           the period that starts on this Monday
  python market_pulse.py --check              how often past results fell inside the ranges
Not covered: company revenue, EPS and NVIDIA guidance (these need company reports, not prices).
"""
from __future__ import annotations

import sys
from datetime import date, timedelta

import numpy as np

import quant

sys.stdout.reconfigure(encoding="utf-8")
FIRST = date(2026, 12, 21)  # a period start; periods follow each other every 14 days
Y, F = (lambda i: {"source": "yahoo", "id": i}), (lambda i: {"source": "fred", "id": i})


def _diff(a, b):
    return {"series": Y(a), "series2": Y(b), "statistic": "return_diff", "dynamics": "log"}


QUESTIONS = {
    "VIX 최고값 (장중)": {"series": Y("^VIX"), "statistic": "max", "intraday": True, "dynamics": "log"},
    "미국 10년 국채 금리 (기간 말, %)": {"series": F("DGS10"), "statistic": "level_at", "dynamics": "diff"},
    "하이일드 스프레드 (기간 말, %)": {"series": F("BAMLH0A0HYM2"), "statistic": "level_at", "dynamics": "diff"},
    "나스닥100 선물 - S&P500 선물 (%p)": _diff("NQ=F", "ES=F"),
    "금 선물 - S&P500 선물 (%p)": _diff("GC=F", "ES=F"),
    "원유 선물 - S&P500 선물 (%p)": _diff("CL=F", "ES=F"),
    "엔비디아 - 마이크로소프트 (%p)": _diff("NVDA", "MSFT"),
    "엔비디아 - 애플 (%p)": _diff("NVDA", "AAPL"),
}


def spec(base: dict, monday: date) -> dict:
    s = {**base, "end": (monday + timedelta(days=11)).isoformat()}
    if base["statistic"] == "max":
        s["start"] = monday.isoformat()
    elif base["statistic"] == "return_diff":
        s["start"] = (monday - timedelta(days=3)).isoformat()  # Friday close before the period
    return s


def period(today: date) -> date:
    """Monday of the period that is running or comes next (from Saturday on, the next one)."""
    k = (today - FIRST).days
    return FIRST + timedelta(days=14 * (k // 14 + (1 if k % 14 >= 12 else 0)))


def vix_history(monday: date, today: date) -> tuple[int, np.ndarray]:
    """What the VIX really did from a similar level (within 12%) over ~12 years. After a sudden jump and fall the simulated
    range runs high, because it still carries the recent large daily moves."""
    s = quant.cut(quant.fetch_yahoo("^VIX", today + timedelta(days=1), 12), today)
    c, h = s.close, s.high
    skip = len(quant.business_days(today, monday - timedelta(days=1)))
    r = [h[i + 1 + skip : i + 11 + skip].max() / c[i] for i in range(len(c) - skip - 11) if abs(c[i] / c[-1] - 1) <= 0.12]
    return len(r), np.percentile(r, [10, 25, 50, 75, 90]) * c[-1]


def table(monday: date, today: date) -> None:
    print(f"기간 {monday} ~ {monday + timedelta(days=11)}  (기준일 {today}, 오늘 이전 자료만 사용)\n")
    print(f"{'문제':34s}{'10%':>9}{'25%':>9}{'50%':>9}{'75%':>9}{'90%':>9}   최근 값")
    for name, base in QUESTIONS.items():
        try:
            r = quant.simulate(spec(base, monday), today)
        except Exception as e:
            print(f"{name}: 계산 실패 ({type(e).__name__}: {str(e)[:80]})")
            continue
        p = r.percentiles
        last = "" if base["statistic"] == "return_diff" else f"{r.last_value:.2f} ({r.last_date})"
        print(f"{name:34s}" + "".join(f"{p[k]:9.2f}" for k in (10, 25, 50, 75, 90)) + f"   {last}")
        if base["statistic"] == "max" and monday >= today:
            n, v = vix_history(monday, today)
            print(f"{'  (과거 비슷한 수준에서 실제로)':34s}" + "".join(f"{x:9.2f}" for x in v) + f"   {n}일의 기록")


def check(periods: int = 65) -> None:
    today = date.today()
    cache: dict = {}

    def fetch(src, as_of):
        k = src["id"]
        if k not in cache:
            cache[k] = (quant.fetch_yahoo(k, today + timedelta(days=1), 8) if src["source"] == "yahoo" else quant.fetch_fred(k, today))
        return cache[k]

    original, quant.fetch = quant.fetch, fetch
    try:
        print(f"{'문제':34s}{'기간 수':>6}{'10~90% 안':>12}{'25~75% 안':>12}{'중앙값보다 위':>12}")
        for name, base in QUESTIONS.items():
            u = []
            for i in range(1, periods + 1):
                m = FIRST - timedelta(days=14 * i)
                try:
                    real = quant.simulate(spec(base, m), m + timedelta(days=14), n=2).percentiles[50]
                    u.append(float(np.mean(quant.simulate(spec(base, m), m, n=3000).samples < real)))
                except ValueError:  # not enough history that far back
                    continue
            u = np.array(u)
            print(f"{name:34s}{len(u):6d}{np.mean((u >= .1) & (u <= .9)):12.0%}{np.mean((u >= .25) & (u <= .75)):12.0%}{np.mean(u > .5):12.0%}")
        print("\n맞는 도구라면 80%, 50%, 50% 근처여야 함")
    finally:
        quant.fetch = original


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "--check":
        check()
    else:
        now = date.today()
        table(date.fromisoformat(arg) if arg else period(now), now)
