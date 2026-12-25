"""
Study 9 Metaculus bot — thin layer on top of the official template (main.py).

What it adds to the template (main.py is kept untouched so template updates are easy to merge):
  1. Ensemble: the "default" forecaster LLM rotates through FORECAST_MODELS
     (Anthropic / OpenAI / Google via OpenRouter by default). The framework then takes the
     median (binary) or the per-percentile aggregate (numeric / multiple choice).
  2. Research: AskNews if ASKNEWS_API_KEY (or ASKNEWS_CLIENT_ID+ASKNEWS_SECRET) is set, otherwise an
     OpenRouter web-search model (`<model>:online`).
  3. Safety: a question is only submitted when enough individual predictions succeed
     (REQUIRED_SUCCESS_RATIO). Any failed question makes the run exit with code 1, so
     GitHub Actions marks the run as failed and e-mails the repo owner.
  4. Modes: minibench / seasonal / tournament (both) / test_questions, plus --dry-run.

Usage (local):
  .venv\\Scripts\\python.exe bot.py --mode test_questions --dry-run
  .venv\\Scripts\\python.exe bot.py --mode minibench
"""

from __future__ import annotations

import argparse
import asyncio
import contextvars
import itertools
import json
import logging
import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import dotenv

dotenv.load_dotenv()

from bot_helpers import check_environment, print_run_summary_banner  # noqa: E402
from forecasting_tools import (  # noqa: E402
    BinaryQuestion,
    DateQuestion,
    ForecastReport,
    GeneralLlm,
    MetaculusClient,
    MultipleChoiceQuestion,
    NumericDistribution,
    NumericQuestion,
    Percentile,
    PredictedOption,
    PredictedOptionList,
)

from main import FallTemplateBot2026  # noqa: E402
import agent  # noqa: E402
import markets  # noqa: E402
import quant  # noqa: E402  (main.py only runs its script under __main__)
import sources  # noqa: E402

logger = logging.getLogger("study9bot")

# ---- configuration (all overridable with environment variables / GitHub "Variables") ----
DEFAULT_FORECAST_MODELS = (
    "openrouter/anthropic/claude-sonnet-5.6,"
    "openrouter/openai/gpt-6.2-sol,"
    "openrouter/google/gemini-4-neon"
)
DEFAULT_HELPER_MODEL = "openrouter/anthropic/claude-haiku-5.5"  # parser + summarizer (cheap)
DEFAULT_RESEARCH_MODEL = "openrouter/anthropic/claude-haiku-5.5:online"  # cheap: research was ~80% of cost with Sonnet
# Used when the main researcher (AskNews / web model) fails, so one flaky
# search call does not cost us the whole question (a skipped question scores 0).
DEFAULT_FALLBACK_RESEARCH_MODEL = "openrouter/openai/gpt-6.1-terra:online"


def _env(name: str, default: str) -> str:
    value = os.getenv(name, "").strip()
    return value or default


def _has_real(name: str) -> bool:
    value = os.getenv(name, "").strip()
    return bool(value) and value != "REPLACE_ME"


# "on": every forecaster researches by itself with tools (agent.py). "off": the old single pass.
AGENT_MODE = _env("AGENT_MODE", "off").lower() == "on"
# Gemini 4: close to Metaculus' best house bot in the same rounds (analysis/expected_performance.py). Opus 5.6 (2026-12-21, no forecasting
# record yet): scores above Fable 5.2 on general benchmarks at half the price, so it can afford about twice the research.
DEFAULT_AGENT_MODELS = "openrouter/anthropic/claude-opus-5.6,openrouter/google/gemini-4-neon"
FORECAST_MODELS = [m.strip() for m in (_env("AGENT_MODELS", DEFAULT_AGENT_MODELS) if AGENT_MODE
                                       else _env("FORECAST_MODELS", DEFAULT_FORECAST_MODELS)).split(",") if m.strip()]
# Agent bot: each model researches once and then answers this many times; the answers are averaged.
PREDICTIONS_PER_MODEL = int(_env("AGENT_ANSWERS", "3") if AGENT_MODE else _env("PREDICTIONS_PER_MODEL", "1"))
# With two models 0.6 would throw the question away when one of them fails.
REQUIRED_SUCCESS_RATIO = float(_env("REQUIRED_SUCCESS_RATIO", "0.6" if len(FORECAST_MODELS) > 2 else "0.5"))
# The seasonal tournament id changes every season (spring 2027 = new id). The
# forecasting-tools constant may lag behind, so it can be overridden here.
SEASON_TOURNAMENT_ID = _env("SEASON_TOURNAMENT_ID", str(MetaculusClient.CURRENT_AI_COMPETITION_ID))
MINIBENCH_ID = _env("MINIBENCH_ID", MetaculusClient.CURRENT_MINIBENCH_ID)
# Auto start: MiniBench rounds that started before this day are never forecast. Credits are judged on the FIRST round a
# bot maker enters, so no earlier round may be touched.
MINIBENCH_START_AFTER = _env("MINIBENCH_START_AFTER", "2027-04-01")  # first entry planned for 2027-04-05 (docs/plan-2027.md)
# Backup runner (GitHub timer) only takes questions open at least this long, so it does not pay twice for the PC's work.
MIN_OPEN_MINUTES = int(_env("MIN_OPEN_MINUTES", "0"))
REPORTS_DIR = Path(_env("REPORTS_DIR", "reports"))


# Probability calibration (extremizing) for binary questions.
# Past-data finding (docs/analysis-2026-12-22.md): the bot consensus is underconfident;
# k=1.4 on log-odds improved log score ~5% out-of-sample. That was for a ~100-bot median,
# so we start weaker and raise it only after checking OUR bot's MiniBench results.
# k=1.0 turns it off. The transform is invertible, so raw forecasts can be recovered later.
# Off for the agent bot: tuned on a ~100-bot median, and bots that pushed their numbers tended to score lower in two maker surveys.
# It has its own setting so that an EXTREMIZE_K left over from the old bot cannot switch it on.
EXTREMIZE_K = float(_env("AGENT_EXTREMIZE_K", "1.0") if AGENT_MODE else _env("EXTREMIZE_K", "1.15"))
PROB_FLOOR, PROB_CEIL = 0.01, 0.99


def extremize(p: float, k: float = EXTREMIZE_K) -> float:
    """Push a probability away from 50% on the log-odds scale: logit(p') = k * logit(p)."""
    p = min(max(float(p), 1e-4), 1 - 1e-4)
    z = k * math.log(p / (1 - p))
    out = 1 / (1 + math.exp(-z))
    return min(max(out, PROB_FLOOR), PROB_CEIL)


# Same idea for multiple choice: p_i' proportional to p_i ** MC_SHARPEN_A.
# Past 3 seasons (docs/analysis-2026-12-22.md): a=1.15 improved log score in every season.
MC_SHARPEN_A = float(_env("AGENT_MC_SHARPEN_A", "1.0") if AGENT_MODE else _env("MC_SHARPEN_A", "1.15"))
MC_FLOOR = 0.005


def sharpen(probs: list[float], a: float = MC_SHARPEN_A) -> list[float]:
    q = [max(float(x), 1e-6) ** a for x in probs]
    total = sum(q)
    q = [max(x / total, MC_FLOOR) for x in q]
    total = sum(q)
    return [x / total for x in q]


# Resolution check: a careful second reading of the resolution criteria vs the research,
# appended to the research so every forecaster sees it. Past big misses were mostly
# misread thresholds/units/sources (docs/analysis-2026-12-22.md section 5). "off" disables.
DEFAULT_RESOLUTION_CHECK_MODEL = "openrouter/anthropic/claude-sonnet-5.6"

RESOLUTION_CHECK_PROMPT = """You are a meticulous referee for a forecasting tournament. Do NOT forecast.
Your only job is to make sure forecasters read the question exactly right.

QUESTION: {title}

RESOLUTION CRITERIA:
{criteria}

FINE PRINT:
{fine_print}

EXTRA DETAILS: {extra}

TODAY: {today}

RESEARCH COLLECTED SO FAR:
{research}

Write a short "resolution check" (max 260 words) with exactly these bullet points:
1. Resolves YES / the measured value is: restate in plain words exactly what must happen or what number is measured.
2. Key details: threshold (number + unit, e.g. billion vs trillion, percent vs percentage points), inclusive/exclusive,
   deadline date and timezone, and the named resolution source.
3. Latest known value or state from the research, with its date, compared to the threshold
   (e.g. "latest 2.06 trillion UAH (Apr 2026) is BELOW the 2.10 threshold"). Say "unknown" if the research does not show it.
4. Status quo: what happens if nothing changes before the deadline?
5. Traps: anything easy to misread (already happened before the window? partial events? source lag or revisions?
   ambiguity Metaculus would likely resolve one way?).
6. Easiest qualifying path: list any smaller, routine, procedural or technical event that would ALSO satisfy the
   literal wording (a side clause in a document, a draft or partial step, a lesser-known actor on the allowed list),
   and any literal condition that could fail even if the headline event happens. Report only paths the text really
   allows; do not guess how likely they are. Say "none" if there are none.
7. Missing info that would most change the answer.
Be concrete and quote numbers. If the research contradicts itself, say so."""


# Quant module for market-price numeric questions (quant.py). Backtest on 37 past questions
# (analysis/backtest_quant.py): quant alone ~= 100-bot median; 50/50 blend was best.
QUANT_MODEL = _env("QUANT_MODEL", "openrouter/anthropic/claude-sonnet-5.6")  # "off" disables the module
QUANT_WEIGHT = float(_env("QUANT_WEIGHT", "0.5"))  # share of the quant CDF in the submitted CDF


# Prediction-market lookup (markets.py): live Kalshi / Manifold prices on the same event, added to the
# research text (not blended into the numbers). About 1 in 5 past bot questions had such a market
# (docs/analysis-2026-12-22.md section 11). Cost: 3 small Haiku calls per question.
MARKETS_MODEL = _env("MARKETS_MODEL", "openrouter/anthropic/claude-haiku-5.5")  # "off" disables the lookup
# Source reader (sources.py): opens the pages named in the question and copies facts, each with a quote
# that code verifies on the page. "off" disables.
SOURCES_MODEL = _env("SOURCES_MODEL", "openrouter/anthropic/claude-sonnet-5.6")  # Haiku missed the newest Fed statement
MARKET_SOURCES = tuple(x.strip() for x in _env("MARKET_SOURCES", "kalshi,manifold").split(",") if x.strip())


# OpenRouter reserves each running request's worst-case cost (max output tokens x price) and refuses new
# requests once the reservations pass the balance (HTTP 402 "in_flight_budget_exhausted": Test Bot run of
# 2026-12-23 with ~$4.6 left; uncapped, one Gemini 4 Neon request alone reserves ~$14). Measured outputs on
# template prompts: 0.2k-1.6k tokens, Gemini on a numeric question 10.8k (mostly thinking) -> 24k leaves room.
FORECAST_MAX_TOKENS = int(_env("FORECAST_MAX_TOKENS", "24000"))
# Gemini 4 Neon thinks long at $15/M output: about half of all cost at its default. "low" gave nearly the
# same percentiles for ~$0.06 instead of ~$0.07-0.30 (2026-12-24, one question). "off" = model default.
GEMINI_EFFORT = _env("GEMINI_EFFORT", "low").lower()
HELPER_MAX_TOKENS = 8000  # research, parser, summarizer, fallback research
SHORT_MAX_TOKENS = 6000  # resolution check, quant spec, market lookup
# Questions forecast at the same time (each runs 3 forecasters at once). Past seasons opened at most
# 6 questions in the same hour, so 2 at a time still finishes well inside the 45-minute job limit.
QUESTION_CONCURRENCY = max(1, int(_env("QUESTION_CONCURRENCY", "4" if AGENT_MODE else "2")))


def _llm(model: str, max_tokens: int = HELPER_MAX_TOKENS) -> GeneralLlm:
    extra = {}
    if "gemini" in model and GEMINI_EFFORT != "off":
        extra["extra_body"] = {"reasoning": {"effort": GEMINI_EFFORT}}
    return GeneralLlm(model=model, timeout=180, allowed_tries=3, max_tokens=max_tokens, **extra)


_question_models: contextvars.ContextVar = contextvars.ContextVar("question_models", default=None)


def _forecaster(model: str, backup_research=None) -> GeneralLlm:
    if not AGENT_MODE:
        return _llm(model, FORECAST_MAX_TOKENS)
    agent.AgentLlm.trace_dir = REPORTS_DIR
    return agent.AgentLlm(model=model, timeout=180, allowed_tries=3, max_tokens=FORECAST_MAX_TOKENS, backup_research=backup_research)


def _average(predictions: list, question, median):
    """Mean instead of the template's median: with several answers from two models the median drops the outer half of them."""
    try:
        if isinstance(question, BinaryQuestion):
            return sum(predictions) / len(predictions)
        if isinstance(question, NumericQuestion | DateQuestion):
            cdfs = [p.get_cdf() for p in predictions]
            mean = NumericDistribution.from_question(
                [Percentile(value=ps[0].value, percentile=sum(p.percentile for p in ps) / len(ps)) for ps in zip(*cdfs)], question)
            mean.get_cdf()  # validate now
            return mean
    except Exception as e:
        logger.warning(f"Averaging failed for {question.page_url}: {str(e)[:200]} - using the median")
    return median


class Study9Bot(FallTemplateBot2026):
    """Template bot + round-robin multi-model ensemble."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._quant_results: dict = {}
        self._question_slots = asyncio.Semaphore(QUESTION_CONCURRENCY)

    async def _run_individual_question_with_error_propagation(self, question):  # type: ignore[override]
        async with self._question_slots:
            note: list = []  # the old single web search: only made when an agent found nothing, and then shared

            async def backup():
                if not note:
                    note.append(asyncio.ensure_future(self._research_with_fallback(question)))
                return await asyncio.shield(note[0])
            _question_models.set(itertools.cycle([_forecaster(m, backup) for m in FORECAST_MODELS]))  # each question gets every model
            return await super()._run_individual_question_with_error_propagation(question)

    _model_cycle = None

    def get_llm(self, purpose: str = "default", guarantee_type=None):  # type: ignore[override]
        if purpose == "default" and len(FORECAST_MODELS) > 1:
            cycle = _question_models.get()
            if cycle is None:
                if Study9Bot._model_cycle is None:
                    Study9Bot._model_cycle = itertools.cycle([_forecaster(m) for m in FORECAST_MODELS])
                cycle = Study9Bot._model_cycle
            if guarantee_type == "string_name":  # only asking for the name must not use up a turn
                return FORECAST_MODELS[0]
            llm = next(cycle)
            return llm
        return super().get_llm(purpose, guarantee_type)

    async def _aggregate_predictions(self, predictions, question):  # type: ignore[override]
        aggregate = await super()._aggregate_predictions(predictions, question)
        if AGENT_MODE and len(predictions) > 2:
            aggregate = _average(predictions, question, aggregate)
        if isinstance(question, BinaryQuestion) and EXTREMIZE_K != 1.0:
            adjusted = extremize(aggregate)
            logger.info(
                f"Calibration {question.page_url}: raw median={aggregate:.3f} -> submitted={adjusted:.3f} (k={EXTREMIZE_K})"
            )
            return adjusted
        res = self._quant_results.get(getattr(question, "id_of_question", None))
        if isinstance(question, NumericQuestion) and res is not None and QUANT_WEIGHT > 0:
            try:
                cdf = aggregate.get_cdf()
                x = [p.value for p in cdf]
                mixed = quant.blend_cdf(x, [p.percentile for p in cdf], res.samples,
                                        question.open_lower_bound, question.open_upper_bound, QUANT_WEIGHT)
                blended = NumericDistribution.from_question(
                    [Percentile(value=v, percentile=pc) for v, pc in zip(x, mixed)], question)
                blended.get_cdf()  # validate now; fall back on any problem
                logger.info(f"Quant blend {question.page_url}: weight={QUANT_WEIGHT}")
                return blended
            except Exception as e:
                logger.warning(f"Quant blend failed for {question.page_url}: {str(e)[:200]} - using LLM forecast only")
            return aggregate
        if isinstance(question, MultipleChoiceQuestion) and MC_SHARPEN_A != 1.0:
            opts = aggregate.predicted_options
            new = sharpen([o.probability for o in opts])
            logger.info(
                f"Calibration {question.page_url}: options "
                + ", ".join(f"{o.option_name[:20]} {o.probability:.2f}->{p:.2f}" for o, p in zip(opts, new))
                + f" (a={MC_SHARPEN_A})"
            )
            return PredictedOptionList(
                predicted_options=[PredictedOption(option_name=o.option_name, probability=p) for o, p in zip(opts, new)]
            )
        return aggregate

    async def run_research(self, question):  # type: ignore[override]
        research, market, direct = await asyncio.gather(
            self._first_note(question), self._market_prices(question), self._read_sources(question))
        if direct:  # first, so the resolution check (which reads the start) always sees it
            research = direct + "\n\n## Web search summary\n" + research
        is_binary = isinstance(question, BinaryQuestion)
        if isinstance(question, (NumericQuestion, BinaryQuestion)) and QUANT_MODEL.lower() not in ("off", "none", "0"):
            try:
                q = await quant.run_quant(GeneralLlm(QUANT_MODEL, temperature=0, timeout=120, allowed_tries=2,
                                                    max_tokens=SHORT_MAX_TOKENS), question, binary=is_binary)
            except Exception as e:
                logger.warning(f"Quant module error for {question.page_url}: {str(e)[:200]}")
                q = None
            if q:
                spec, res = q
                if not is_binary:  # yes/no: shown to the forecasters only, never blended into the number
                    self._quant_results[question.id_of_question] = res
                research += (
                    "\n\n## Quant model (statistical baseline from market data)\n"
                    + res.as_text(spec)
                    + "\nThis baseline is well calibrated on past questions. Start from it and move away only for "
                    "specific known events (scheduled data, announcements) that the random-walk model cannot know."
                )
        if market:
            research += "\n\n" + market
        check = await self._resolution_check(question, research)
        if check:
            research += "\n\n## Resolution check (careful independent reading of the criteria)\n" + check
        return research

    async def _first_note(self, question) -> str:
        if AGENT_MODE:  # a shared first note would lead both models to the same mistakes
            return "(No web search has been done yet.)"
        return await self._research_with_fallback(question)

    async def _market_prices(self, question) -> str | None:
        if MARKETS_MODEL.lower() in ("off", "none", "0"):
            return None
        try:
            llm = GeneralLlm(MARKETS_MODEL, temperature=0, timeout=90, allowed_tries=2, max_tokens=SHORT_MAX_TOKENS)
            return await markets.lookup(llm, question, MARKET_SOURCES)
        except Exception as e:  # optional step: never lose the question because of it
            logger.warning(f"Market lookup failed for {question.page_url}: {str(e)[:200]}")
            return None

    async def _read_sources(self, question) -> str | None:
        if SOURCES_MODEL.lower() in ("off", "none", "0"):
            return None
        try:
            llm = GeneralLlm(SOURCES_MODEL, temperature=0, timeout=90, allowed_tries=2, max_tokens=SHORT_MAX_TOKENS)
            return await sources.read_sources(llm, question)
        except Exception as e:  # optional step: never lose the question because of it
            logger.warning(f"Source reader failed for {question.page_url}: {str(e)[:200]}")
            return None

    async def _resolution_check(self, question, research: str) -> str | None:
        model = _env("RESOLUTION_CHECK_MODEL", DEFAULT_RESOLUTION_CHECK_MODEL)
        if model.lower() in ("off", "none", "0", ""):
            return None
        extra = []
        for attr in ("unit_of_measure", "lower_bound", "upper_bound", "open_lower_bound", "open_upper_bound", "options"):
            v = getattr(question, attr, None)
            if v not in (None, ""):
                extra.append(f"{attr}={v}")
        prompt = RESOLUTION_CHECK_PROMPT.format(
            title=question.question_text,
            criteria=getattr(question, "resolution_criteria", "") or "(none)",
            fine_print=getattr(question, "fine_print", "") or "(none)",
            extra="; ".join(extra) or "(none)",
            today=datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            research=(research or "")[:12000],
        )
        try:
            out = await _llm(model, SHORT_MAX_TOKENS).invoke(prompt)
            return out.strip() if out and out.strip() else None
        except Exception as e:  # never lose the question because of this optional step
            logger.warning(f"Resolution check failed for {question.page_url}: {str(e)[:200]}")
            return None

    async def _research_with_fallback(self, question) -> str:
        """Main researcher -> fallback web model -> no research (never lose the question here)."""
        try:
            research = await super().run_research(question)
            if research and research.strip():
                return research
            logger.warning(f"Empty research for {question.page_url}; trying fallback")
        except Exception as e:
            logger.warning(f"Main research failed for {question.page_url}: {str(e)[:300]}; trying fallback")
        try:
            fallback = _llm(_env("FALLBACK_RESEARCH_MODEL", DEFAULT_FALLBACK_RESEARCH_MODEL))
            prompt = self._get_research_prompt(question, fallback)
            research = await fallback.invoke(prompt)
            if research and research.strip():
                return "(Research from fallback model)\n" + research
        except Exception as e:
            logger.warning(f"Fallback research failed for {question.page_url}: {str(e)[:300]}")
        logger.error(f"NO RESEARCH for {question.page_url} - forecasting from question text only")
        return "No research is available for this question (search failed). Rely on base rates and the question text."


def build_bot(publish: bool) -> Study9Bot:
    if _has_real("ASKNEWS_API_KEY") or (_has_real("ASKNEWS_CLIENT_ID") and _has_real("ASKNEWS_SECRET")):
        researcher: str | GeneralLlm = "asknews/news-summaries"
    else:
        researcher = _llm(_env("RESEARCH_MODEL", DEFAULT_RESEARCH_MODEL))
    helper = _llm(_env("HELPER_MODEL", DEFAULT_HELPER_MODEL))
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    return Study9Bot(
        research_reports_per_question=1,
        predictions_per_research_report=PREDICTIONS_PER_MODEL * len(FORECAST_MODELS),
        use_research_summary_to_forecast=False,
        publish_reports_to_metaculus=publish,
        folder_to_save_reports_to=str(REPORTS_DIR),
        skip_previously_forecasted_questions=True,
        extra_metadata_in_explanation=True,
        required_successful_predictions=REQUIRED_SUCCESS_RATIO,
        llms={
            "default": _forecaster(FORECAST_MODELS[0]),
            "summarizer": helper,
            "researcher": researcher,
            "parser": helper,
        },
    )


def _targets(mode: str) -> list[str | int]:
    def as_id(v: str) -> str | int:
        return int(v) if v.isdigit() else v

    if mode == "minibench":
        return [as_id(MINIBENCH_ID)]
    if mode == "seasonal":
        return [as_id(SEASON_TOURNAMENT_ID)]
    if mode == "tournament":
        return [as_id(SEASON_TOURNAMENT_ID), as_id(MINIBENCH_ID)]
    if mode == "test_questions":
        return ["bot-testing-area"]
    raise ValueError(mode)


def _pick_diverse(questions: list, n: int) -> list:
    """Pick up to n questions, one of each question type first (for smoke tests)."""
    picked, seen = [], set()
    for q in questions:
        if type(q).__name__ not in seen:
            seen.add(type(q).__name__)
            picked.append(q)
    for q in questions:
        if len(picked) >= n:
            break
        if q not in picked:
            picked.append(q)
    return picked[:n]


def current_minibench() -> int | None:
    """Id of the active MiniBench round, or None while it is still a round we must not enter. Errors are raised (no forecasts)."""
    import requests

    r = requests.get(
        f"https://www.metaculus.com/api/projects/tournaments/{MINIBENCH_ID}/",
        headers={"Authorization": f"Token {os.getenv('METACULUS_TOKEN', '').strip()}"},
        timeout=30,
    )
    r.raise_for_status()
    d = r.json()
    start = str(d["start_date"])[:10]
    datetime.strptime(start, "%Y-%m-%d")
    if start < MINIBENCH_START_AFTER:
        logger.info(f"MiniBench round {d['id']} started {start}: waiting for one that starts on or after {MINIBENCH_START_AFTER}")
        return None
    logger.info(f"MiniBench round {d['id']} started {start}: entering")
    return int(d["id"])


def _open_long_enough(questions: list) -> list:
    if MIN_OPEN_MINUTES <= 0:
        return questions
    now = datetime.now(timezone.utc)
    keep = []
    for q in questions:
        t = q.open_time
        if t is not None and t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        if t is None or (now - t).total_seconds() >= MIN_OPEN_MINUTES * 60:
            keep.append(q)
    logger.info(f"Backup runner: {len(keep)} of {len(questions)} open question(s) are at least {MIN_OPEN_MINUTES} min old")
    return keep


async def run(mode: str, publish: bool, max_questions: int = 0) -> list[ForecastReport | BaseException]:
    bot = build_bot(publish)
    if mode == "test_questions":
        bot.skip_previously_forecasted_questions = False
    results: list[ForecastReport | BaseException] = []
    for target in _targets(mode):
        logger.info(f"=== Forecasting on tournament: {target} ===")
        try:
            if str(target) == str(MINIBENCH_ID):
                target = current_minibench()
                if target is None:
                    continue
            questions = _open_long_enough(bot.metaculus_client.get_all_open_questions_from_tournament(target))
            if max_questions > 0:
                questions = _pick_diverse(questions, max_questions)
                logger.info(f"Limiting to {len(questions)} question(s): {[q.page_url for q in questions]}")
            results += await bot.forecast_questions(questions, return_exceptions=True)
        except Exception as e:  # e.g. tournament id not found, API down
            logger.exception(f"Could not load tournament {target}")
            results.append(e)
    try:
        bot.log_report_summary(results, raise_errors=False)  # type: ignore[arg-type]
    except Exception:
        logger.exception("log_report_summary failed (ignored)")
    return results


def write_github_summary(mode: str, publish: bool, results: list) -> None:
    path = os.getenv("GITHUB_STEP_SUMMARY")
    ok = [r for r in results if isinstance(r, ForecastReport)]
    bad = [r for r in results if not isinstance(r, ForecastReport)]
    lines = [
        f"## Study9 bot run — {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC",
        f"- mode: `{mode}`, publish: `{publish}`, models: `{', '.join(FORECAST_MODELS)}`",
        f"- forecasts made: **{len(ok)}**, failures: **{len(bad)}**",
    ]
    for r in ok:
        lines.append(f"  - {r.question.page_url}")
    for e in bad:
        lines.append(f"  - ERROR: `{str(e)[:300]}`")
    text = "\n".join(lines) + "\n"
    print(text)
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)


def write_run_status(results: list) -> None:
    """Small result file for scheduled_run.py (failure alerts). Only written when RUN_STATUS_FILE is set."""
    path = os.getenv("RUN_STATUS_FILE")
    if not path:
        return
    ok = [r for r in results if isinstance(r, ForecastReport)]
    bad = [r for r in results if not isinstance(r, ForecastReport)]
    status = {
        "ok": len(ok),
        "failed": len(bad),
        "no_research": sum("No research is available for this question" in (r.explanation or "") for r in ok),
        "partial": sum(bool(r.errors) for r in ok),  # submitted, but some model or step failed
        "error": str(bad[0])[:200] if bad else "",
    }
    try:
        Path(path).write_text(json.dumps(status), encoding="utf-8")
    except OSError as e:
        logger.warning(f"Could not write run status: {e}")


def preflight() -> bool:
    """Check both keys before doing any work. Never prints the key values."""
    import requests

    ok = True
    token = os.getenv("METACULUS_TOKEN", "").strip()
    try:
        r = requests.get(
            "https://www.metaculus.com/api/users/me/",
            headers={"Authorization": f"Token {token}"},
            timeout=30,
        )
        if r.ok:
            me = r.json()
            logger.info(f"Metaculus OK: account={me.get('username')} is_bot={me.get('is_bot')}")
        else:
            ok = False
            logger.error(
                f"METACULUS_TOKEN rejected (HTTP {r.status_code}). Token length={len(token)} "
                "(a valid token is 40 characters; re-paste only the value, not 'METACULUS_TOKEN=...')."
            )
    except Exception as e:
        ok = False
        logger.error(f"Could not reach Metaculus: {e}")

    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if key:
        try:
            r = requests.get(
                "https://openrouter.ai/api/v1/key",
                headers={"Authorization": f"Bearer {key}"},
                timeout=30,
            )
            if r.ok:
                d = r.json().get("data", {})
                logger.info(f"OpenRouter OK: limit_remaining={d.get('limit_remaining')} usage={d.get('usage')}")
            else:
                ok = False
                logger.error(f"OPENROUTER_API_KEY rejected (HTTP {r.status_code}). Key length={len(key)}")
        except Exception as e:
            logger.warning(f"Could not check OpenRouter key: {e}")
    if not ok:
        write_github_summary("preflight", False, [RuntimeError("Key check failed - see log (keys are never printed)")])
    return ok


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["minibench", "seasonal", "tournament", "test_questions"], default="tournament")
    parser.add_argument("--dry-run", action="store_true", help="forecast but do NOT submit to Metaculus")
    parser.add_argument("--max-questions", type=int, default=0, help="only forecast N questions per tournament (testing)")
    args = parser.parse_args()
    publish = not args.dry_run

    check_environment(strict=True)
    logger.info(f"mode={args.mode} publish={publish} models={FORECAST_MODELS} season={SEASON_TOURNAMENT_ID}")
    for name in ("METACULUS_TOKEN", "OPENROUTER_API_KEY"):  # tolerate stray spaces/newlines in pasted secrets
        if os.getenv(name):
            os.environ[name] = os.environ[name].strip()
    if not preflight():
        return 1
    results =asyncio.run(run(args.mode, publish, args.max_questions))
    write_github_summary(args.mode, publish, results)
    write_run_status(results)
    try:
        print_run_summary_banner(results, will_publish=publish, tournament_url=None)
    except Exception:
        pass
    failures = [r for r in results if not isinstance(r, ForecastReport)]
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
