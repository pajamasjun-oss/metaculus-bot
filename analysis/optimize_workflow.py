"""Which mix of AI models per workflow step is best for the money? (2026-12-25, no API cost)

Enumerates search x source reader x criteria check x forecasters, and repeats the choice under many
draws of the uncertain assumptions. This is a MODEL built on public benchmarks of mostly PREVIOUS
model generations, not a measurement of our bot. Units: Metaculus FutureEval points per question.

Evidence used
- Forecaster skill: FutureEval model leaderboard (Opus 5 High 15.9, Fable 5 High 15.6, GPT-5.6 Sol High 11.8,
  Gemini 3.1 Pro High 11.8, Sonnet 5 10.3, Haiku 4.5 1.8, pros 34.2); order checked against BTF-3 and ForecastBench.
- High vs normal effort, 9 pairs on the same board: mean about +2.0, median +1.35, two of nine slightly negative.
- Averaging: ForecastGym found no gain of 4 models over the best one -> errors are highly correlated.
- Search skill: Deep Research Bench (Sonnet 4.6 low .50, GPT-5.5 low .49, Gemini 3 Flash .50, Haiku 4.5 .46, small GPTs .35-.43).
- Value of research: scaffolded bots beat bare models by 5-11 points; search service matters more than model (ForecastGym).
- Cost: our own runs of 2026-12-24/25 ($0.27 per question in total), scaled by list price for untested models.
"""
import itertools, sys
import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
rng = np.random.default_rng(7)
N = int(sys.argv[1]) if len(sys.argv) > 1 else 400
PRO = 34.2

# name: (skill mean, sd, cost, company)
F = {"Opus": (14.5, 2.2, .064, "A"), "Opus-high": (15.9, 2.0, .16, "A"), "Fable": (14.5, 2.4, .128, "A"),
     "Sonnet": (10.3, 2.4, .032, "A"), "Sonnet-high": (11.6, 2.4, .08, "A"),
     "Sol": (10.5, 2.4, .018, "O"), "Sol-high": (11.8, 2.4, .045, "O"), "Astra": (12.3, 2.6, .072, "O"),
     "Gemini-low": (10.5, 2.5, .09, "G"), "Gemini": (11.8, 2.5, .15, "G"), "Haiku": (4.0, 2.5, .002, "A")}
# search: (share of the useful facts found, sd, cost, company = search service)
Q = {"Haiku": (.46, .05, .025, "A"), "Terra": (.45, .06, .07, "O"), "GeminiHelium": (.50, .05, .10, "G"),
     "Sonnet": (.51, .04, .118, "A"), "Sol": (.49, .05, .118, "O"), "Opus": (.52, .04, .216, "A")}
R = {"off": (0, 0, 0), "Haiku": (.25, .08, .003), "Sonnet": (.40, .08, .061), "Opus": (.42, .08, .122)}
C = {"off": (0, 0, 0), "Haiku": (.3, .6, .002), "Sonnet": (.8, .8, .025), "Opus": (.95, .9, .05)}
FIXED = .013  # price module, market lookup, parser, summary

fn, qn = list(F), list(Q)
fs = [c for k in (1, 2, 3, 4) for c in itertools.combinations_with_replacement(range(len(fn)), k)]
qs = [c for k in (1, 2, 3) for c in itertools.combinations(range(len(qn)), k)]
rs = [(q, r, c) for q in qs for r in R for c in C]
cf = np.array([sum(F[fn[i]][2] for i in c) for c in fs])
cr = np.array([sum(Q[qn[i]][2] for i in q) + R[r][2] + C[c][2] + FIXED for q, r, c in rs])
W = np.zeros((len(fs), len(fn)))
for a, c in enumerate(fs):
    for i in c: W[a, i] += 1 / len(c)
single = np.array([len({F[fn[i]][3] for i in c}) == 1 for c in fs]); comp = np.array([F[n][3] for n in fn]); qc = [Q[n][3] for n in qn]
print(f"combinations: {len(fs) * len(rs):,}  draws: {N}")


def draw(mean=False):
    g = (lambda s: 0) if mean else (lambda s: rng.normal(0, s))
    u = (lambda a, b: (a + b) / 2) if mean else rng.uniform
    maker = {m: g(1.5) for m in "AOG"}  # a whole company can be better/worse than its previous generation
    v = PRO - np.array([min(F[n][0] + g(F[n][1]) + maker[F[n][3]], PRO - 3) for n in fn])
    rho = u(.68, .94); same = min(rho + u(.02, .10), .985)  # error correlation between / within companies
    K = np.where(comp[:, None] == comp[None], same, rho); sd = np.sqrt(v)
    within = min(same + .02, .99)  # the same model asked twice
    V = K * sd[:, None] * sd[None]; np.fill_diagonal(V, within * v)
    var = ((W @ V) * W).sum(1)
    for a, c in enumerate(fs):  # own noise that repeating the same model averages away
        var[a] += sum((c.count(i) / len(c)) ** 2 / c.count(i) * (1 - within) * v[i] for i in set(c))
    f = PRO - var - single * u(.1, .5)  # one company only: lost questions when it is down
    val = u(8, 25); ov_s, ov_d = u(.6, .9), u(.35, .75)  # overlap of what two searches find: same / different service
    cov = [np.clip(Q[n][0] + g(Q[n][1]), .2, .8) for n in qn]; rd = {k: max(R[k][0] + g(R[k][1]), 0) for k in R}
    chk = {k: C[k][0] + g(C[k][1]) for k in C}
    out = []
    for q, r, c in rs:
        miss, seen = 1.0, []
        for i in sorted(q, key=lambda i: -cov[i]):
            ov = max([ov_s if qc[i] == qc[j] else ov_d for j in seen], default=0); miss *= 1 - cov[i] * (1 - ov); seen.append(i)
        miss *= 1 - rd[r] * .7
        out.append(val * (1 - miss) + chk[c])
    return f, np.array(out)


def name(k):
    a, b = divmod(k, len(rs)); q, r, c = rs[b]
    return f"예측[{'+'.join(fn[i] for i in fs[a])}] 검색[{'+'.join(qn[i] for i in q)}] 원본[{r}] 판정[{c}]"


def key(f, q, r, c):
    return fs.index(tuple(sorted(fn.index(x) for x in f))) * len(rs) + rs.index((tuple(sorted(qn.index(x) for x in q)), r, c))


cost = (cf[:, None] + cr[None]).ravel()
named = {"현재": key(["Sonnet", "Sol", "Gemini-low"], ["Haiku"], "Sonnet", "Sonnet"),
         "A (Opus+Sol)": key(["Opus", "Sol"], ["Haiku"], "Sonnet", "Sonnet"),
         "B (A+Terra 검색)": key(["Opus", "Sol"], ["Haiku", "Terra"], "Sonnet", "Sonnet"),
         "Opus 1개": key(["Opus"], ["Haiku"], "Sonnet", "Sonnet"),
         "Opus 1개+Terra": key(["Opus"], ["Haiku", "Terra"], "Sonnet", "Sonnet"),
         "Opus 2번": key(["Opus", "Opus"], ["Haiku"], "Sonnet", "Sonnet"),
         "Opus2+Sol": key(["Opus", "Opus", "Sol"], ["Haiku"], "Sonnet", "Sonnet"),
         "Opus2+Sol+Terra": key(["Opus", "Opus", "Sol"], ["Haiku", "Terra"], "Sonnet", "Sonnet"),
         "Opus+Astra+Terra": key(["Opus", "Astra"], ["Haiku", "Terra"], "Sonnet", "Sonnet"),
         "Opus-high+Sol-high+Terra": key(["Opus-high", "Sol-high"], ["Haiku", "Terra"], "Sonnet", "Sonnet"),
         "Opus+Sol-high+Terra": key(["Opus", "Sol-high"], ["Haiku", "Terra"], "Sonnet", "Sonnet"),
         "Opus2+Sol-high+Terra": key(["Opus", "Opus", "Sol-high"], ["Haiku", "Terra"], "Sonnet", "Sonnet"),
         "Opus+Sol-high+3검색": key(["Opus", "Sol-high"], ["Haiku", "Terra", "GeminiHelium"], "Sonnet", "Sonnet"),
         "Opus+Sol-high+Terra,원본Haiku": key(["Opus", "Sol-high"], ["Haiku", "Terra"], "Haiku", "Sonnet"),
         "현재+Terra": key(["Sonnet", "Sol", "Gemini-low"], ["Haiku", "Terra"], "Sonnet", "Sonnet"),
         "Opus-high+Terra": key(["Opus-high"], ["Haiku", "Terra"], "Sonnet", "Sonnet")}
BUD = (.20, .27, .35, .42, .60)
tot = np.zeros(len(cost)); diffs = {n: [] for n in named}; best = {b: [] for b in BUD}
for _ in range(N):
    f, r = draw(); s = (f[:, None] + r[None]).ravel(); tot += s
    for n, k in named.items(): diffs[n].append(s[k] - s[named["현재"]])
    for b in BUD: best[b].append(int(np.where(cost <= b, s, -1e9).argmax()))
m = tot / N
print("\n[조합 비교] 현재 조합 대비 점수 차이 (평균, 80% 범위, 현재보다 나을 비율)")
for n, k in named.items():
    d = np.array(diffs[n]); print(f"  {n:26s} ${cost[k]:.2f}/문제  60문제 ${cost[k]*60:4.0f}  {d.mean():+5.2f}  ({np.quantile(d,.1):+.1f}..{np.quantile(d,.9):+.1f})  {np.mean(d>0):.0%}")
for b in BUD:
    ok = np.where(cost <= b, m, -1e9); o = np.argsort(-ok)[:4]
    print(f"\n[예산 ${b:.2f}/문제] 평균 점수가 가장 높은 조합")
    for k in o: print(f"  {m[k]-m[named['현재']]:+5.2f}  ${cost[k]:.3f}  {name(k)}")
    cnt = lambda g: {a: f"{c/N:.0%}" for a, c in sorted(__import__('collections').Counter(x for k in best[b] for x in g(k)).items(), key=lambda t: -t[1])[:7]}
    print("  가정별 최적에 뽑힌 비율 | 예측:", cnt(lambda k: {fn[i] for i in fs[k // len(rs)]}), "| 예측 개수:", cnt(lambda k: [len(fs[k // len(rs)])]))
    print("     검색:", cnt(lambda k: [qn[i] for i in rs[k % len(rs)][0]]), "| 원본:", cnt(lambda k: [rs[k % len(rs)][1]]), "| 판정:", cnt(lambda k: [rs[k % len(rs)][2]]))
print("\n[한 단계만 바꿀 때] B 조합 기준, $0.01당 점수")
B = named["B (A+Terra 검색)"]
for t, k in {"판정 확인 빼기": key(["Opus", "Sol"], ["Haiku", "Terra"], "Sonnet", "off"), "원본 읽기 빼기": key(["Opus", "Sol"], ["Haiku", "Terra"], "off", "Sonnet"),
             "원본 읽기 Haiku": key(["Opus", "Sol"], ["Haiku", "Terra"], "Haiku", "Sonnet"), "원본 읽기 Opus": key(["Opus", "Sol"], ["Haiku", "Terra"], "Opus", "Sonnet"),
             "Terra 검색 빼기": key(["Opus", "Sol"], ["Haiku"], "Sonnet", "Sonnet"), "검색 Sonnet 1개로": key(["Opus", "Sol"], ["Sonnet"], "Sonnet", "Sonnet"),
             "검색 Haiku+Gemini": key(["Opus", "Sol"], ["Haiku", "GeminiHelium"], "Sonnet", "Sonnet"), "검색 3곳": key(["Opus", "Sol"], ["Haiku", "Terra", "GeminiHelium"], "Sonnet", "Sonnet"),
             "Sol 빼기": key(["Opus"], ["Haiku", "Terra"], "Sonnet", "Sonnet"), "Opus->Sonnet": key(["Sonnet", "Sol"], ["Haiku", "Terra"], "Sonnet", "Sonnet"),
             "Gemini 추가": key(["Opus", "Sol", "Gemini-low"], ["Haiku", "Terra"], "Sonnet", "Sonnet"), "Opus 깊게": key(["Opus-high", "Sol"], ["Haiku", "Terra"], "Sonnet", "Sonnet"),
             "Sol 깊게": key(["Opus", "Sol-high"], ["Haiku", "Terra"], "Sonnet", "Sonnet")}.items():
    print(f"  {t:20s} 점수 {m[k]-m[B]:+5.2f}  비용 {cost[k]-cost[B]:+.3f}")
