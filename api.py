import os
from pathlib import Path

from fastapi import FastAPI, Query

from utils import load_json

DATA_PATH = Path(os.getenv("DATA_PATH", "data/map.geojson"))

app = FastAPI(
    title="Lab Search DACH API",
    description="Read-only GeoJSON API for healthcare providers in the DACH region."
    )

_cache: dict = {"mtime": None, "features": []}


def get_features() -> list[dict]:
    """Loads `map.geojson` and reloads it only when the file's modification timestamp changes."""
    mtime = DATA_PATH.stat().st_mtime
    if _cache["mtime"] != mtime:
        _cache["features"] = load_json(DATA_PATH)["features"]
        _cache["mtime"] = mtime
    return _cache["features"]


@app.get("/health")
def health() -> dict:
    """Checks API availability and returns the total count of loaded provider entries."""
    return {"status": "ok", "entries": len(get_features())}


@app.get("/providers")
def providers(
    limit: int = Query(2000, ge=1, le=5000),
    category: str | None = Query(None, description="dexa oder lab"),
    country: str | None = Query(None, description="z. B. Deutschland, Österreich, Schweiz"),
    status: str | None = Query(None, description="raw, auto, needs_review oder verified"),
) -> dict:
    """Returns matching provider entries as a GeoJSON FeatureCollection."""
    selected = []
    for f in get_features():
        p = f["properties"]
        if category and category not in p.get("categories", []):
            continue
        if country and (p.get("address") or {}).get("country") != country:
            continue
        if status and p["meta"]["status"] != status:
            continue
        selected.append(f)
        if len(selected) >= limit:
            break
    return {"type": "FeatureCollection", "features": selected}
