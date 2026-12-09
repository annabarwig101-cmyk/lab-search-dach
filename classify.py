import argparse
from collections.abc import Iterator
from datetime import date
from functools import lru_cache
import logging
from pathlib import Path
import re
import ollama
from pydantic import create_model
from tqdm import tqdm

from utils import load_json, write_json
from registry import (
    CURRENCY,
    DISTINCT_PROMPT,
    QUESTIONS,
    SERVICES,
    SYSTEM_PROMPT,
    USER_PROMPT,
    Question,
    Service,
    questions_for,
    services_for,
)
from schema import ANSWER_TYPES, ServiceDetail, initialize_QA_template
from scraper import fetch_page_text

logger = logging.getLogger(__name__)


def normalize_text(text: str) -> str:
    """Collapses whitespace, lowercases text, and strips punctuation/quotes."""
    return re.sub(r"\s+", " ", text).casefold().strip(" .…\"„“")


def find_quote_source(quote: str | None, snippets_by_url: dict[str, str]) -> str | None:
    """Finds the first URL whose normalized page text contains the normalized `quote`.

    Returns `None` if `quote` is empty or cannot be matched to any source snippet.
    """
    if not quote or not (normalized_quote := normalize_text(quote)):
        return None
    return next(
        (url for url, snippet in snippets_by_url.items() if normalized_quote in normalize_text(snippet)),
        None,
    )


def normalize_currency(raw: str | None) -> str | None:
    """Map currency symbols or names to ISO codes (e.g. '€' -> 'EUR')."""
    key = (raw or "").strip().casefold()
    return CURRENCY.get(key, key.upper() or None)


@lru_cache(maxsize=None)
def build_answer_model(service_key: str, question_keys: tuple[str, ...]):
    """Dynamically builds and caches a Pydantic model for structured LM output validation."""
    fields = {k: (ANSWER_TYPES[QUESTIONS[k].type], ...) for k in question_keys}
    return create_model(f"Answers_{service_key}", **fields)


def build_user_prompt(service: Service, context: str) -> str:
    """Constructs the formatted user prompt with additional information."""
    siblings = [s for s in services_for([service.category]) if s.key != service.key]
    distinct = (
        DISTINCT_PROMPT.format(items="\n".join(f"- {s.name}: {s.description}" for s in siblings))
        if siblings
        else ""
    )
    questions = "\n".join(
        f'- "{q.key}": {q.prompt.format(name=service.name)}' for q in questions_for(service)
    )
    return USER_PROMPT.format(
        name=service.name,
        description=service.description,
        distinct=distinct,
        questions=questions,
        context=context,
    )


def answer_to_fact(question: Question, answer, snippets_by_url: dict[str, str]) -> dict:
    """Convert a validated LM answer into a ServiceDetail dictionary with quote verification."""
    fact = ServiceDetail().model_dump(mode="json")
    if answer.value is None or (question.type == "price" and not answer.value > 0):
        return fact

    source_url = find_quote_source(answer.quote, snippets_by_url)
    fact.update(
        value=answer.value,
        evidence=answer.quote,
        source_url=source_url,
        confidence=answer.confidence if source_url else "low",  # Downgrade unverified quotes
    )
    if question.type == "price":
        fact["currency"] = normalize_currency(answer.currency)
    return fact


def classify_service(
    service: Service, urls: list[str], model: str, max_chars: int
    ) -> dict[str, dict] | None:
    """Run a single LM call per service using the full text of all discovered pages."""
    pages_by_url = {url: text for url in urls if (text := fetch_page_text(url))}
    if not pages_by_url:
        return None

    context = "\n\n".join(f"[Source: {url}]\n{text}" for url, text in pages_by_url.items())[:max_chars]
    questions = questions_for(service)
    AnswerSchema = build_answer_model(service.key, tuple(q.key for q in questions))

    response = ollama.chat(
        model=model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_prompt(service, context)},
        ],
        format=AnswerSchema.model_json_schema(),
        options={"temperature": 0},
    )
    parsed = AnswerSchema.model_validate_json(response["message"]["content"])
    facts = {q.key: answer_to_fact(q, getattr(parsed, q.key), pages_by_url) for q in questions}

    # Clear follow-up answers if the service itself is explicitly not offered
    if facts.get("offered", {}).get("value") is False:
        facts.update({k: ServiceDetail().model_dump(mode="json") for k in facts if k != "offered"})

    return facts


def classify_provider(props: dict, urls: list[str], model: str, max_chars: int, only_services: set[str] | None = None,) -> dict[str, dict]:
    """Classify all applicable services for a single provider."""
    results: dict[str, dict] = {}
    for service in services_for(props["categories"]):
        if only_services and service.key not in only_services:
            continue
        try:
            if facts := classify_service(service, urls, model, max_chars):
                results[service.key] = facts
        except Exception as exc:
            logger.warning("%s / %s failed: %s", props["id"], service.key, exc)
    return results

def determine_review_status(services: dict[str, dict[str, dict]]) -> str:
    """Return 'auto' if at least one fact is known and all known facts have high confidence + source."""
    known = [fact for facts in services.values() for fact in facts.values() if fact.get("value") is not None]
    is_reliable = bool(known) and all(
        fact.get("confidence") == "high" and fact.get("source_url") for fact in known
    )
    return "auto" if is_reliable else "needs_review"


def apply_classification(props: dict, results: dict[str, dict], model: str) -> None:
    """Merge extracted service facts into provider properties and update metadata."""
    for key, facts in results.items():
        props["services"][key] = {**initialize_QA_template(), **facts}
    props["meta"].update(
        status=determine_review_status(props["services"]),
        last_checked=date.today().isoformat(),
        extraction=f"{model}@v2",
    )


def select_pending_features(
    features: list[dict], id2urls: dict, *, force: bool, target_ids: set[str]
) -> Iterator[dict]:
    """Yield GeoJSON features eligible for classification."""
    for feature in features:
        if feature["id"] not in id2urls or (target_ids and feature["id"] not in target_ids):
            continue
        status = feature["properties"]["meta"]["status"]
        if status == "verified" or (status != "raw" and not force):
            continue
        yield feature


def run_pipeline(args: argparse.Namespace) -> None:
    """Load data, run LM classification with periodic checkpointing, and save results."""
    data_path = args.dir / args.data
    urls_path = args.dir / args.urls
    data, id2urls = load_json(data_path), load_json(urls_path)

    force = args.force or bool(args.service)
    todo = list(
        select_pending_features(data["features"], id2urls, force=force, target_ids=set(args.ids or []))
    )[: args.limit]
    only_services = set(args.service) if args.service else None
    logger.info("%d entries queued for classification", len(todo))

    try:
        for idx, feature in enumerate(tqdm(todo, desc="Classifying"), 1):
            if results := classify_provider(feature["properties"], id2urls[feature["id"]], args.model, args.max_chars, only_services):
                apply_classification(feature["properties"], results, args.model)
            else:
                logger.info("%s: no results (no matching pages or extraction error)", feature["id"])

            if idx % args.save_every == 0:
                write_json(data_path, data)
    finally:
        write_json(data_path, data)


def main() -> None:
    p = argparse.ArgumentParser(description="Extract structured service facts from websites via language model.")
    p.add_argument("--data", type=Path, default=Path("map.geojson"))
    p.add_argument("--urls", type=Path, default=Path("id2urls.json"))
    p.add_argument("-d", "--dir", type=Path, default=Path(), help="Base directory for files")
    p.add_argument("--model", default="granite4.1:3b")
    p.add_argument("--max-chars", type=int, default=60000, help="Max context characters sent to the LLM")
    p.add_argument("--limit", type=int, help="Process only the first N entries")
    p.add_argument("--ids", nargs="+", help="Process only specific IDs (e.g. node/123)")
    p.add_argument("--service", nargs="+", choices=list(SERVICES), help="Re-classify only these services")
    p.add_argument("--force", action="store_true", help="Re-process already classified entries (except 'verified')")
    p.add_argument("--save-every", type=int, default=10, help="Checkpoint interval")
    args = p.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    run_pipeline(args)


if __name__ == "__main__":
    main()
