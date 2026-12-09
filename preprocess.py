import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from functools import partial
import logging
from pathlib import Path
from typing import Any
from tqdm import tqdm

from utils import load_json, validate_geojson, write_json
from scraper import find_relevant_urls
from registry import CATEGORIES, COUNTRIES, services_for
from schema import Address, Entry, Meta, initialize_QA_template

logger = logging.getLogger(__name__)


def clean_url(raw: Any) -> str | None:
    """Normalizes a raw URL string by stripping whitespace and ensuring an HTTP(S) scheme."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    raw = raw.strip()
    return raw if raw.startswith(("http://", "https://")) else f"https://{raw}"


def lookup_country(key: str | None) -> str | None:
    """Resolves a country code to its standardized name using the `COUNTRIES` mapping."""
    if not key:
        return None
    return COUNTRIES.get(key.upper())


def create_entry(feature: dict[str, Any], category: str) -> Entry | None:
    """Converts a Overpass GeoJSON feature into a structured `Entry` model using 
    address details, website URLs, and category-specific QA templates. 
    Returns `None`if the feature lacks a valid ID or geometry.
    """
    tags = feature.get("properties") or {}
    fid = str(feature.get("id") or tags.get("@id") or "")
    if not fid or not feature.get("geometry"):
        return None

    return Entry(
        id=fid,
        name=tags.get("name"),
        categories=[category],
        address=Address(
            street=tags.get("addr:street"),
            housenumber=tags.get("addr:housenumber"),
            postcode=tags.get("addr:postcode"),
            city=tags.get("addr:city"),
            country=lookup_country(tags.get("addr:country")),
        ),
        website=clean_url(tags.get("website") or tags.get("contact:website") or tags.get("url")),
        services={s.key: initialize_QA_template() for s in services_for([category])},
        meta=Meta(last_checked=date.today()),
    )



def merge_entries(src: Path, tgt: Path, category: str) -> dict[str, str]:
    """Converts features from `src` and merges them into the target GeoJSON file `tgt`.
    Returns a mapping of entry IDs to their cleaned website URLs.
    """
    data = load_json(src)
    validate_geojson(data)
    existing = {f["id"]: f for f in load_json(tgt)["features"]} if tgt.exists() else {}
    sites: dict[str, str] = {}

    for feature in tqdm(data["features"], desc="Processing", unit="entry"):
        entry = create_entry(feature, category)
        if entry is None:
            logger.warning("Skipped feature (missing ID or geometry)")
            continue

        if entry.id in existing:
            props = existing[entry.id]["properties"]
            if category not in props["categories"]:
                props["categories"].append(category)
                for s in services_for([category]):
                    props["services"].setdefault(s.key, initialize_QA_template())
        else:
            existing[entry.id] = {
                "type": "Feature",
                "id": entry.id,
                "geometry": feature["geometry"],
                "properties": entry.model_dump(mode="json"),
            }

        if entry.website:
            sites[entry.id] = entry.website

    write_json(tgt, {"type": "FeatureCollection", "features": list(existing.values())})
    logger.info("Saved %d entries to %s", len(existing), tgt)
    return sites


def discover_subpages(sites: dict[str, str], out: Path, workers: int, limit: int) -> None:
    """Searches relevant subpages for new website entries and saves them to `out`.
    Skips entry IDs already present in `out` and writes the updated `id -> URLs` lookup as JSON.
    """
    known = load_json(out) if out.exists() else {}
    todo = {entry_id: website for entry_id, website in sites.items() if entry_id not in known}
    logger.info("Discovering subpages for %d websites (%d already known)", len(todo), len(known))

    with ThreadPoolExecutor(max_workers=workers) as pool:
        worker_fn = partial(find_relevant_urls, limit=limit)
        results = list(
            tqdm(pool.map(worker_fn, todo.values()), total=len(todo), desc="Discovering")
        )

    known.update(zip(todo, results))
    write_json(out, known)


def main() -> None:
    p = argparse.ArgumentParser(description="Convert and merge GeoJSON data.")
    p.add_argument("input", type=Path, help="Input GeoJSON file path")
    p.add_argument("-c", "--category", required=True, choices=list(CATEGORIES))
    p.add_argument("-o", "--output", type=Path, default=Path("map.geojson"))
    p.add_argument("-d", "--dir", type=Path, default=Path(), help="Base directory for files")
    p.add_argument("-l", "--limit", type=int, default=3, help="Max subpages per website")
    p.add_argument("-w", "--workers", type=int, default=8, help="Number of worker threads")
    p.add_argument(
        "--discover",
        action="store_true",
        help="Discover relevant subpages via sitemaps and save to id2urls.json",
    )
    args = p.parse_args()

    input_path = args.dir / args.input
    output_path = args.dir / args.output

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    try:
        sites = merge_entries(input_path, output_path, args.category)
    except (FileNotFoundError, ValueError) as exc:
        logger.error("Processing failed: %s", exc)
        raise SystemExit(1) from exc

    if args.discover:
        discover_subpages(sites, output_path.with_name("id2urls.json"), args.workers, args.limit)


if __name__ == "__main__":
    main()




