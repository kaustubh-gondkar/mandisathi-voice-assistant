"""Run optional, live OpenRouter quality checks for the intent and voice services.

Run from the repository root with ``python -m evals.run_evals``. This script makes
real OpenRouter requests and is intentionally excluded from the default pytest suite.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from openai import AsyncOpenAI

from app.core.config import Settings
from app.models.schemas import MandiComparison, MandiRecord, ParsedQuery
from app.services.llm import LLMService


DATASET_PATH = Path(__file__).with_name("dataset.json")
METRICS = ("Intent accuracy", "Groundedness", "Brevity", "TTS cleanliness")
NUMBER_PATTERN = re.compile(r"(?<![\w.])(?:₹\s*)?(\d[\d,]*(?:\.\d+)?)(?![\w.])")
SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?।॥])(?:\s+|$)")
MARKDOWN_PATTERN = re.compile(r"[*#`_]|-|[•‣▪◦⁃]")
EMOJI_PATTERN = re.compile(r"[\U0001F000-\U0001FAFF\u2600-\u27BF]")
DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


@dataclass
class CaseResult:
    case_id: str
    user_input: str
    metric_pass: dict[str, bool] = field(default_factory=dict)
    failures: dict[str, str] = field(default_factory=dict)
    reply: str | None = None


def build_fixed_comparison() -> MandiComparison:
    """Return a stable voice fixture; never call Agmarknet during an eval run."""
    selected = MandiRecord(
        market="APMC Lasalgaon",
        district="Nashik",
        state="Maharashtra",
        commodity="Onion",
        min_price=1200,
        max_price=1800,
        modal_price=1500,
        arrival_date="2026-12-30",
    )
    best = MandiRecord(
        market="Pimpalgaon Baswant",
        district="Nashik",
        state="Maharashtra",
        commodity="Onion",
        min_price=1400,
        max_price=2100,
        modal_price=1800,
        arrival_date="2026-12-30",
    )
    return MandiComparison(
        district="Nashik",
        commodity="Onion",
        records=[selected, best],
        requested_mandi=selected,
        best_nearby_mandi=best,
        min_price=selected.min_price,
        max_price=selected.max_price,
        modal_price=selected.modal_price,
        price_unit=selected.price_unit,
        modal_price_per_kg=selected.modal_price_per_kg,
    )


def _load_cases() -> list[dict[str, Any]]:
    with DATASET_PATH.open(encoding="utf-8") as dataset_file:
        cases = json.load(dataset_file)
    if not isinstance(cases, list) or len(cases) != 15:
        raise ValueError(f"Expected exactly 15 eval cases in {DATASET_PATH}")
    ids = [case.get("id") for case in cases]
    if len(set(ids)) != len(ids):
        raise ValueError("Eval case IDs must be unique")
    for case in cases:
        if not isinstance(case.get("input"), str) or not isinstance(
            case.get("expected"), dict
        ):
            raise ValueError(f"Malformed eval case: {case.get('id', '<unknown>')}")
        if set(case["expected"]) != {"commodity", "district", "reply_language"}:
            raise ValueError(
                f"Invalid expected fields in eval case {case.get('id', '<unknown>')}"
            )
    return cases


def _intent_mismatches(query: ParsedQuery, expected: dict[str, Any]) -> list[str]:
    actual = {
        "commodity": query.commodity,
        "district": query.district,
        "reply_language": query.reply_language,
    }
    mismatches = []
    for field, expected_value in expected.items():
        actual_value = actual[field]
        if field == "commodity" and isinstance(actual_value, str) and isinstance(
            expected_value, str
        ):
            # Unknown/unavailable commodity names have no Agmarknet alias entry;
            # compare their canonical English labels without treating casing as intent.
            matches = " ".join(actual_value.casefold().split()) == " ".join(
                expected_value.casefold().split()
            )
        else:
            matches = actual_value == expected_value
        if not matches:
            mismatches.append(
                f"{field}: expected {expected_value!r}, got {actual_value!r}"
            )
    return mismatches


def _as_decimal(value: str) -> Decimal | None:
    normalized = value.translate(DEVANAGARI_DIGITS).replace(",", "")
    try:
        return Decimal(normalized).normalize()
    except InvalidOperation:
        return None


def _comparison_prices(comparison: MandiComparison) -> set[Decimal]:
    """Collect all supplied price fields, including modal per-kg values."""
    values = [
        comparison.min_price,
        comparison.max_price,
        comparison.modal_price,
        comparison.modal_price_per_kg,
    ]
    for record in comparison.records:
        values.extend(
            (record.min_price, record.max_price, record.modal_price, record.modal_price_per_kg)
        )
    return {
        Decimal(str(value)).normalize()
        for value in values
        if value is not None
    }


def _ungrounded_numbers(reply: str, comparison: MandiComparison) -> list[str]:
    allowed = _comparison_prices(comparison)
    unexpected: list[str] = []
    for match in NUMBER_PATTERN.finditer(reply):
        original = match.group(1)
        number = _as_decimal(original)
        if number is None or number not in allowed:
            unexpected.append(original)
    return unexpected


def _brevity_failure(reply: str) -> str | None:
    sentences = [
        sentence.strip()
        for sentence in SENTENCE_BOUNDARY.split(reply.strip())
        if sentence.strip()
    ]
    words = len(reply.split())
    if not 1 <= len(sentences) <= 2:
        return f"expected 1–2 sentences, got {len(sentences)}"
    if words > 40:
        return f"expected at most 40 words, got {words}"
    return None


def _tts_failure(reply: str) -> str | None:
    if MARKDOWN_PATTERN.search(reply):
        return "contains markdown characters, a hyphen, or a bullet"
    if EMOJI_PATTERN.search(reply):
        return "contains an emoji"
    return None


async def _evaluate_case(
    service: LLMService,
    case: dict[str, Any],
    comparison: MandiComparison,
) -> CaseResult:
    result = CaseResult(case_id=case["id"], user_input=case["input"])
    query: ParsedQuery | None = None
    try:
        query = await service.extract_intent(case["input"])
        mismatches = _intent_mismatches(query, case["expected"])
        result.metric_pass["Intent accuracy"] = not mismatches
        if mismatches:
            result.failures["Intent accuracy"] = "; ".join(mismatches)
    except Exception as exc:
        result.metric_pass["Intent accuracy"] = False
        result.failures["Intent accuracy"] = f"extract_intent failed: {type(exc).__name__}: {exc}"

    if query is None:
        for metric in METRICS[1:]:
            result.metric_pass[metric] = False
            result.failures[metric] = "not run because intent extraction failed"
        return result

    try:
        result.reply = await service.compose_voice_reply(query, comparison)
    except Exception as exc:
        for metric in METRICS[1:]:
            result.metric_pass[metric] = False
            result.failures[metric] = f"compose_voice_reply failed: {type(exc).__name__}: {exc}"
        return result

    unexpected = _ungrounded_numbers(result.reply, comparison)
    result.metric_pass["Groundedness"] = not unexpected
    if unexpected:
        result.failures["Groundedness"] = (
            "price number(s) absent from fixture: " + ", ".join(unexpected)
        )

    brevity_failure = _brevity_failure(result.reply)
    result.metric_pass["Brevity"] = brevity_failure is None
    if brevity_failure:
        result.failures["Brevity"] = brevity_failure

    tts_failure = _tts_failure(result.reply)
    result.metric_pass["TTS cleanliness"] = tts_failure is None
    if tts_failure:
        result.failures["TTS cleanliness"] = tts_failure
    return result


def _print_summary(results: list[CaseResult], model: str) -> None:
    print(f"OpenRouter live evals | model: {model} | cases: {len(results)}")
    print(f"{'Metric':<22} {'Pass rate':>13} {'Passed':>10}")
    print("-" * 48)
    for metric in METRICS:
        passed = sum(result.metric_pass.get(metric, False) for result in results)
        rate = 100 * passed / len(results) if results else 0
        print(f"{metric:<22} {rate:>11.1f}% {passed:>5}/{len(results):<4}")

    failed_results = [result for result in results if result.failures]
    if not failed_results:
        print("\nFailing cases: none")
        return

    print("\nFailing cases:")
    for result in failed_results:
        metric_names = ", ".join(result.failures)
        print(f"- {result.case_id} [{metric_names}]")
        print(f"  Input: {result.user_input}")
        for metric, reason in result.failures.items():
            print(f"  {metric}: {reason}")
        if result.reply:
            print(f"  Reply: {result.reply}")


async def _run() -> int:
    settings = Settings()
    if not settings.openrouter_api_key:
        print(
            "OPENROUTER_API_KEY is required. Configure it in the environment or .env "
            "before running live evals.",
            file=sys.stderr,
        )
        return 2

    client = AsyncOpenAI(
        api_key=settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
        timeout=45.0,
        max_retries=1,
    )
    service = LLMService(settings, client=client)
    cases = _load_cases()
    comparison = build_fixed_comparison()
    try:
        results = []
        for case in cases:
            results.append(await _evaluate_case(service, case, comparison))
    finally:
        await client.close()

    _print_summary(results, settings.openrouter_model)
    return 0 if all(all(result.metric_pass.values()) for result in results) else 1


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        return asyncio.run(_run())
    except KeyboardInterrupt:
        print("Eval run cancelled.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
