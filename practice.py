"""Practice without entering: forecast tournament questions that are already CLOSED for answers but not yet resolved, score them later.

Rules kept here (Metaculus resources page): never use open or upcoming tournament questions; nothing is submitted; no page collection.
The ledger stays on this PC (data/ is not committed).

  python practice.py prompt KEY                 what the forecaster gets to read
  python practice.py tool NAME 'JSON'           the bot's own free tools (open_page, prediction_markets, price_model, calculate)
  python practice.py record KEY MODEL 'JSON'    {"p": 0.3} | {"options": {"A": 0.6, "B": 0.4}} | {"percentiles": {"10": 1, "50": 2, "90": 4}}, plus "why"
  python practice.py resolve KEY ANSWER         yes / no / option name / number, after checking the outcome
  python practice.py report
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import statistics as st
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
FILE = Path(__file__).parent / "data" / "practice.json"
MAX_LATE_DAYS = 2  # a forecast made later than this after closing has seen news the entrants had not: research check only, no score
ASK = {"binary": 'The last line of your answer is: "Probability: ZZ%", 0-100',
       "multiple_choice": "The last lines of your answer give a probability for every option, one per line: Option: ZZ% (sum 100%)",
       "numeric": "The last lines of your answer give your 10th, 20th, 40th, 50th, 60th, 80th and 90th percentiles, one per line: Percentile 10: X"}


def load() -> dict:
    return json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else {}


def save(d: dict) -> None:
    FILE.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def add(key: str, title: str, kind: str, closed: str, resolves: str, criteria: str = "", options=None) -> None:
    d = load()
    d.setdefault(key, {"title": title, "kind": kind, "closed": closed, "resolves": resolves, "criteria": criteria, "options": options, "forecasts": [], "answer": None})
    save(d)


def prompt(key: str) -> str:
    import agent
    q = load()[key]
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return (agent.SYSTEM.format(today=today) + "\n\n=====\n\n"
            f"Question: {q['title']}\n\nResolution criteria: {q['criteria'] or '(only the title is available; read it literally)'}\n"
            + (f"Options: {', '.join(q['options'])}\n" if q["options"] else "") + f"The outcome is decided on {q['resolves']}. Today is {today}.\n\n"
            "Before answering you write:\n(a) The time left until the outcome is known.\n(b) The status quo outcome if nothing changed.\n"
            "(c) A scenario for each side, or for a surprisingly low and a surprisingly high result.\n"
            "Good forecasters put extra weight on the status quo outcome since the world changes slowly most of the time.\n\n" + ASK[q["kind"]])


def method() -> str:
    """Short fingerprint of the way of working (agent.py), so a better score can be traced to the method or to the AI."""
    return hashlib.sha256((Path(__file__).parent / "agent.py").read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:6]


def fair(q: dict, f: dict) -> bool:
    return (datetime.fromisoformat(f["at"][:10]) - datetime.fromisoformat(q["closed"][:10])).days <= MAX_LATE_DAYS


def score(q: dict, f: dict) -> float | None:
    """Binary and multiple choice: 0 = pure guessing, 100 = certain and right. Numbers: % of the mistake of nothing, see report."""
    a = q["answer"]
    if a is None:
        return None
    if q["kind"] == "binary":
        p = min(max(f["p"], 0.01), 0.99)
        return 100 * (1 + math.log2(p if a == "yes" else 1 - p))
    if q["kind"] == "multiple_choice":
        p = min(max(f["options"].get(a, 0.0), 0.005), 0.99)
        return 100 * (1 + math.log(p) / math.log(len(f["options"])))
    return None


def report() -> None:
    d = load()
    by: dict[str, list[float]] = {}
    for k, q in d.items():
        for f in q["forecasts"]:
            s = score(q, f)
            shown = (f"{f['p']:.0%} yes" if "p" in f else ", ".join(f"{o} {p:.0%}" for o, p in f["options"].items()) if "options" in f
                     else "10/50/90%: " + "/".join(str(f["percentiles"].get(x)) for x in ("10", "50", "90")))
            tail = "waiting" if q["answer"] is None else f"answer {q['answer']}" + (f", score {s:+.0f}" if s is not None else "")
            if q["answer"] is not None and "percentiles" in f:
                lo, hi = float(f["percentiles"]["10"]), float(f["percentiles"]["90"])
                tail += ", inside the 80% range" if lo <= float(q["answer"]) <= hi else ", OUTSIDE the 80% range"
            tail += "" if fair(q, f) else " (too late after closing: research check, not counted)"
            print(f"{k} [{f['model']}] {q['title'][:80]} | {shown} | {tail}")
            if s is not None and fair(q, f):
                by.setdefault(f"{f['model']} / method {f.get('method', '?')}", []).append(s)
    for m, x in by.items():
        err = st.stdev(x) / math.sqrt(len(x)) if len(x) > 1 else float("nan")
        print(f"\n{m}: average {st.mean(x):+.1f} (rough error {err:.1f}) on {len(x)} scored questions")


def main() -> None:
    cmd, *a = sys.argv[1:] or ["report"]
    if cmd == "prompt":
        print(prompt(a[0]))
    elif cmd == "tool":
        import agent
        if a[0] not in ("open_page", "prediction_markets", "price_model", "calculate"):
            raise SystemExit("not a free tool")
        try:
            print(asyncio.run(agent.RUNNERS[a[0]](None, json.loads(a[1]), ""))[0])
        except Exception as e:
            print(f"Error: {type(e).__name__}: {str(e)[:200]}")
    elif cmd == "record":
        d, f = load(), json.loads(a[2])
        if d[a[0]]["answer"] is not None:
            raise SystemExit("already resolved: a forecast now would be cheating")
        d[a[0]]["forecasts"].append({"model": a[1], "method": method(), "at": datetime.now(timezone.utc).isoformat()[:16], **f})
        save(d)
    elif cmd == "resolve":
        d = load()
        d[a[0]]["answer"] = a[1].lower() if d[a[0]]["kind"] == "binary" else a[1]
        save(d)
    else:
        report()


if __name__ == "__main__":
    main()
