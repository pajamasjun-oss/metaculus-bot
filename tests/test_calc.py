"""Free tests of calc.py: correct answers, break-out attempts, and limits. Run: python tests/test_calc.py"""
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.stdout.reconfigure(encoding="utf-8")
os.environ["OPENROUTER_API_KEY"] = "SECRET-MARK"
import calc  # noqa: E402

GOOD = {  # code -> expected start of the output
    "print(round(1 - np.exp(-3.2), 4))": "0.9592",
    "2 + 3": "5",
    "import math\nfrom scipy.stats import poisson, norm\nprint(round(poisson.sf(4, 3.2), 4), round(norm.cdf(1.96), 4), math.comb(5, 2))": "0.2194 0.975 10",
    "from scipy import stats\nprint(round(stats.binom.cdf(3, 10, 0.4), 4), stats.norm.cdf([0, 1]).shape, round(stats.norm.ppf(0.9, 10, 2), 3))": "0.3823 (2,) 12.563",
    "import numpy as np\nrng = np.random.default_rng(1)\nx = rng.normal(100, 5, 200000)\nprint(round((x > 105).mean(), 2))": "0.16",
    "from datetime import date, timedelta\nprint((date(2027, 1, 11) - date(2026, 12, 25)).days, date(2026,12,25) + timedelta(days=3))": "17 2026-12-28",
    "import datetime as dt\nprint(dt.date(2026, 1, 1).weekday())": "3",
    "def f(n, p=.5):\n    s = 0\n    for i in range(n):\n        s += p ** i\n    return s\nprint(f'{f(3):.2f}', {k: v for k, v in zip('ab', [1, 2])})": "1.75 {'a': 1, 'b': 2}",
    "x = np.arange(5)\na, b = np.polyfit(x, 2*x+1, 1)\nprint(round(a), round(b), np.percentile([1,2,3], [10, 90]).tolist())": "2 1 [1.2, 2.8]",
    "```python\nprint(7)\n```": "7",
}
BAD = """import os
import subprocess
from os import environ
open('x')
eval('1')
exec('1')
__import__('os')
getattr(np, 'load')
().__class__.__bases__
print.__self__
np.load('x')
np.fromfile('x')
np.ctypeslib
np.array([1]).tofile('x')
np.array([1]).dump('x')
'{0.__class__}'.format(1)
f'{(1).__class__}'
(lambda: 1).__globals__
from numpy import load
from math import *
import numpy.ctypeslib
class A: pass
globals()
vars()
_x = 1
def f(__a): return 1
import math as __m
global x
[x for x in (1,)].__iter__
try:\\n  1\\nexcept Exception as e: e
raise ValueError
with x: pass
del x
np.random.default_rng().bit_generator
type(1)
breakpoint()
input()
@print\\ndef f(): return 1
async def f(): return 1
(yield)
x := 1
(x := 1)""".split("\n")
HEAVY = ["while True: pass", "9 ** 9 ** 9", "x = [0] * 10 ** 10\nprint(len(x))", "np.ones(10 ** 10).sum()", "'a' * 10 ** 11",
         "x = [1]\nwhile True: x = x + x", "def f(): return f()\nf()", "print(sum(range(10 ** 12)))"]


def main():
    t = time.time()
    with ThreadPoolExecutor(4) as ex:
        for (code, want), got in zip(GOOD.items(), ex.map(calc.run_calc, GOOD)):
            assert got.startswith(want), (code, got)
        print(f"ok  {len(GOOD)} calculations correct")

        bad = [b.replace("\\n", "\n") for b in BAD]
        for code, got in zip(bad, ex.map(calc.run_calc, bad)):
            assert got.startswith("Error"), (code, got)
        print(f"ok  {len(bad)} forbidden commands refused")

        for code, got in zip(HEAVY, ex.map(calc.run_calc, HEAVY)):
            assert got.startswith("Error"), (code, got[:200])
            print("    ", repr(code[:38]), "->", got[:95])
        print("ok  endless and oversized work stopped")

    seen, keep = [], calc.subprocess.run  # second wall: the separate process gets no keys, and checks the code again itself
    calc.subprocess.run = lambda *a, **k: (seen.append(k["env"]), keep(*a, **k))[1]
    check, calc.check = calc.check, lambda code: None
    try:
        got = calc.run_calc("import os\nprint(os.environ)")
    finally:
        calc.subprocess.run, calc.check = keep, check
    assert "SECRET" not in str(seen) + got and len(seen) == 1 and "Refused" in got, got
    got = calc.run_calc("print('a')\nprint(1/0)")
    assert "a" in got and "ZeroDivisionError" in got and "line 2" in got, got
    assert len(calc.run_calc("for i in range(9999): print(i)")) < calc.MAX_OUT + 20
    print(f"ok  no keys, clear error messages, long output cut ({time.time() - t:.0f}s)")


if __name__ == "__main__":
    main()
