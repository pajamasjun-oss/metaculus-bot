"""Calculator tool for the agent: runs a small, restricted subset of Python written by the forecasting model.

The model reads untrusted web pages, so a page could try to make it write harmful code. Therefore:
  1. Only listed syntax, names and attributes are accepted (no imports except the stand-ins below, no names or
     attributes starting with "_", no files, no internet, no access to this program or its keys).
  2. The code runs in a separate process with an empty environment (no API keys) and hard limits on processor time
     and memory, set by the operating system.

    run_calc("print(1 - np.exp(-3.2))") -> "0.9592..."
Test: python tests/test_calc.py
"""
from __future__ import annotations

import ast
import os
import subprocess
import sys
import threading

MAX_CODE = 6000
MAX_OUT = 4000
CPU_SECONDS = 8
WALL_SECONDS = 20
MEMORY_MB = 500
_slots = threading.BoundedSemaphore(2)  # at most two calculations at once on this PC

NODES = tuple(getattr(ast, n) for n in """Module Expr Assign AugAssign AnnAssign For While If IfExp Break Continue Pass FunctionDef Lambda
Return arguments arg keyword Call Name Load Store Constant BinOp UnaryOp BoolOp Compare Add Sub Mult Div FloorDiv Mod Pow USub UAdd Not
Invert And Or BitAnd BitOr BitXor LShift RShift Eq NotEq Lt LtE Gt GtE In NotIn Is IsNot List Tuple Dict Set ListComp SetComp DictComp
GeneratorExp comprehension Subscript Slice Starred JoinedStr FormattedValue Attribute Import ImportFrom alias""".split())

NP = """array asarray arange linspace zeros ones full empty concatenate stack vstack hstack column_stack repeat tile where select clip
maximum minimum abs absolute sqrt exp expm1 log log1p log2 log10 power sin cos tan arctan floor ceil round rint sign sum prod mean median
std var min max amin amax argmin argmax argsort sort unique cumsum cumprod diff percentile quantile nanmean nanmedian nanstd nansum
nanpercentile nanquantile corrcoef cov dot outer polyfit polyval histogram bincount searchsorted interp average any all isnan isfinite
count_nonzero convolve digitize flip roll triu tril eye diag meshgrid isin allclose float64 int64 nan inf pi e newaxis""".split()
NP_RANDOM = """seed normal standard_normal uniform poisson binomial lognormal exponential gamma beta standard_t choice random rand randn
randint integers negative_binomial triangular shuffle permutation multivariate_normal dirichlet multinomial geometric laplace logistic
weibull default_rng""".split()
MATH = """sqrt exp expm1 log log1p log2 log10 pow sin cos tan atan floor ceil fabs factorial comb perm erf erfc gamma lgamma fsum prod
isnan isfinite hypot pi e inf nan""".split()
STATISTICS = "mean median stdev pstdev variance pvariance quantiles fmean geometric_mean mode linear_regression correlation".split()
RANDOM = "seed random uniform gauss normalvariate expovariate choice choices sample randint shuffle betavariate gammavariate lognormvariate triangular".split()
METHODS = """append extend insert pop remove index count items keys values get update copy add union intersection difference split strip
join replace startswith endswith lower upper reshape ravel flatten astype tolist T shape size ndim transpose slope intercept
cdf sf pmf pdf ppf rvs date datetime timedelta today days total_seconds year month day weekday isoformat fromisoformat strftime
strptime toordinal linalg lstsq solve inv random stats norm poisson binom""".split()
ATTRS = set(NP) | set(NP_RANDOM) | set(MATH) | set(STATISTICS) | set(RANDOM) | set(METHODS)
BUILTINS = """abs all any bool dict enumerate filter float int len list map max min pow print range reversed round set sorted str sum tuple
zip divmod""".split()
MODULES = {"math", "numpy", "numpy.random", "statistics", "random", "datetime", "scipy", "scipy.stats"}


class Refused(ValueError):
    pass


def check(code: str) -> ast.Module:
    """Parse and refuse anything outside the allowed subset."""
    if len(code) > MAX_CODE:
        raise Refused(f"code is longer than {MAX_CODE} characters")
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError) as e:
        raise Refused(f"syntax: {e}") from None
    for n in ast.walk(tree):
        line = f" (line {n.lineno})" if hasattr(n, "lineno") else ""
        if not isinstance(n, NODES):
            raise Refused(f"{type(n).__name__} is not available here{line}")
        if isinstance(n, ast.Attribute) and n.attr not in ATTRS:
            raise Refused(f".{n.attr} is not available here{line}")
        if isinstance(n, ast.FunctionDef) and n.decorator_list:
            raise Refused(f"decorators are not available here{line}")
        if isinstance(n, ast.ImportFrom) and (n.level or n.module not in MODULES or any(a.name not in ATTRS for a in n.names)):
            raise Refused(f"this import is not available here{line}")
        if isinstance(n, ast.Import) and any(a.name not in MODULES for a in n.names):
            raise Refused(f"only {', '.join(sorted(MODULES))} can be imported{line}")
        names = [getattr(n, "id", None), getattr(n, "name", None), getattr(n, "arg", None)]
        names += [x for a in getattr(n, "names", []) for x in (a.asname, a.name)]
        if any(isinstance(x, str) and x.startswith("_") for x in names):
            raise Refused(f"names starting with _ are not available here{line}")
    return tree


def run_calc(code: str) -> str:
    code = str(code or "").strip()
    if code.startswith("```"):
        code = code.strip("`").removeprefix("python").strip()
    if not code:
        return "Error: empty code."
    try:
        check(code)
    except Refused as e:
        return f"Error: {e}"
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "SystemRoot") if k in os.environ}
    env |= {"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1", "PYTHONIOENCODING": "utf-8"}
    flags = (subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS) if os.name == "nt" else 0
    with _slots:
        try:
            p = subprocess.run([sys.executable, "-I", os.path.abspath(__file__), "--child"], input=code.encode(), capture_output=True,
                               timeout=WALL_SECONDS, env=env, creationflags=flags, cwd=os.path.dirname(os.path.abspath(__file__)))
        except subprocess.TimeoutExpired:
            return "Error: the calculation took too long. Make it smaller."
    out = p.stdout.decode("utf-8", "replace").strip()
    if p.returncode != 0:
        why = p.stderr.decode("utf-8", "replace").strip().splitlines()
        if why and why[-1].startswith("CALC "):
            return (f"Output before the error:\n{out[:1500]}\n" if out else "Error: ") + why[-1][5:]
        return f"Error: stopped, over the limit of {CPU_SECONDS} s of work or {MEMORY_MB} MB of memory. Make it smaller."
    if not out:
        return "Error: nothing was printed. Use print()."
    return out if len(out) <= MAX_OUT else out[:MAX_OUT] + "\n...(cut)"


# ---------------------------------------------------------------- inside the separate process
def _limit() -> None:
    """Hard limits by the operating system; if they cannot be set the calculation does not run."""
    if os.name != "nt":
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_MB * 3 << 20, MEMORY_MB * 3 << 20))  # address space, larger than real use
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
        return
    import ctypes
    from ctypes import wintypes as w

    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64), ("LimitFlags", w.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", w.DWORD), ("Affinity", ctypes.c_size_t), ("PriorityClass", w.DWORD),
                    ("SchedulingClass", w.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("Basic", Basic), ("Io", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = w.HANDLE
    k.CreateJobObjectW.argtypes = [w.LPVOID, w.LPCWSTR]
    k.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD]
    k.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    k.GetCurrentProcess.restype = w.HANDLE
    info = Extended()
    info.Basic.LimitFlags = 0x2 | 0x8 | 0x100  # processor time, number of processes, memory per process
    info.Basic.PerProcessUserTimeLimit = CPU_SECONDS * 10_000_000
    info.Basic.ActiveProcessLimit = 1
    info.ProcessMemoryLimit = MEMORY_MB << 20
    job = k.CreateJobObjectW(None, None)
    if not (job and k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
            and k.AssignProcessToJobObject(job, k.GetCurrentProcess())):
        raise OSError(f"no limits: {ctypes.get_last_error()}")


def _space() -> tuple[dict, dict]:
    """The names the code may use, and the stand-ins for importable modules."""
    import datetime
    import math
    import random
    import statistics
    from types import SimpleNamespace as NS

    import numpy as np

    def pick(mod, names):
        return {n: getattr(mod, n) for n in names if hasattr(mod, n)}

    def each(f):  # one number or a list/array of numbers
        def g(x, *a):
            return np.array([f(float(v), *a) for v in np.ravel(x)]).reshape(np.shape(x)) if np.ndim(x) else f(float(x), *a)
        return g

    ncdf = each(lambda x, m=0.0, s=1.0: 0.5 * math.erfc(-(x - m) / (s * math.sqrt(2))))

    def pois(k, mu):
        return math.exp(k * math.log(mu) - mu - math.lgamma(k + 1)) if k >= 0 and k == int(k) and mu > 0 else float(k == 0 and mu == 0)

    def binom(k, n, p):
        if k < 0 or k > n or k != int(k):
            return 0.0
        if p <= 0 or p >= 1:
            return float(k == (0 if p <= 0 else n))
        return math.exp(math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1) + k * math.log(p) + (n - k) * math.log1p(-p))

    def summed(pmf):
        return lambda k, *a: min(1.0, math.fsum(pmf(i, *a) for i in range(int(math.floor(k)) + 1))) if k >= 0 else 0.0

    def dist(pmf):
        cdf = summed(pmf)
        return NS(pmf=each(pmf), cdf=each(cdf), sf=each(lambda k, *a: max(0.0, 1 - cdf(k, *a))))

    stats = NS(norm=NS(cdf=ncdf, sf=each(lambda x, m=0.0, s=1.0: 0.5 * math.erfc((x - m) / (s * math.sqrt(2)))),
                       ppf=each(lambda p, m=0.0, s=1.0: statistics.NormalDist(m, s).inv_cdf(p)),
                       pdf=each(lambda x, m=0.0, s=1.0: statistics.NormalDist(m, s).pdf(x))),
               poisson=dist(pois), binom=dist(binom))
    nprandom = NS(**pick(np.random, NP_RANDOM))
    numpy = NS(**pick(np, NP), random=nprandom, linalg=NS(**pick(np.linalg, ["lstsq", "solve", "inv"])))
    mods = {"math": NS(**pick(math, MATH)), "numpy": numpy, "numpy.random": nprandom, "statistics": NS(**pick(statistics, STATISTICS)),
            "random": NS(**pick(random, RANDOM)), "datetime": NS(**pick(datetime, ["date", "datetime", "timedelta"])),
            "scipy": NS(stats=stats), "scipy.stats": stats}
    import builtins

    def numpy_only(name, *a, **k):  # numpy's own methods look up their parts this way; the code itself cannot name it
        if name.split(".")[0] != "numpy" or name not in sys.modules:
            raise ImportError("not available here")
        return builtins.__import__(name, *a, **k)

    names = {"__builtins__": {b: getattr(builtins, b) for b in BUILTINS} | {"__import__": numpy_only},
             "np": numpy, "numpy": numpy, "math": mods["math"], "statistics": mods["statistics"], "random": mods["random"],
             "datetime": mods["datetime"], "stats": stats}
    return names, mods


def _child() -> None:
    code = sys.stdin.buffer.read().decode()
    try:
        names, mods = _space()  # numpy is loaded before the limits start
        _limit()
        tree = check(code)

        class Imports(ast.NodeTransformer):  # an import only gives a stand-in a name
            def visit_Import(self, n):
                for a in n.names:
                    names[a.asname or a.name.split(".")[0]] = mods[a.name if a.asname else a.name.split(".")[0]]
                return ast.copy_location(ast.Pass(), n)

            def visit_ImportFrom(self, n):
                for a in n.names:
                    names[a.asname or a.name] = getattr(mods[n.module], a.name)
                return ast.copy_location(ast.Pass(), n)
        tree = Imports().visit(tree)
        if tree.body and isinstance(tree.body[-1], ast.Expr):  # show the value of a last line without print()
            v = tree.body[-1].value
            if not (isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id == "print"):
                tree.body[-1].value = ast.Call(ast.Name("print", ast.Load()), [v], [])
                ast.fix_missing_locations(tree)
        exec(compile(tree, "calc", "exec"), names)
        sys.stdout.flush()
    except BaseException as e:
        try:
            sys.stdout.flush()
        except Exception:
            pass
        tb, line = e.__traceback__, ""
        while tb:
            if tb.tb_frame.f_code.co_filename == "calc":
                line = f" (line {tb.tb_lineno})"
            tb = tb.tb_next
        sys.stderr.write(f"\nCALC {type(e).__name__}: {' '.join(str(e).split())[:200]}{line}\n")
        sys.stderr.flush()
        os._exit(1)


if __name__ == "__main__" and "--child" in sys.argv:
    _child()
