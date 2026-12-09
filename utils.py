import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def load_json(file_path: Path) -> Any:
    """Loads and parses JSON data."""
    if not file_path.is_file():
        raise FileNotFoundError(f"Input file not found: {file_path}")
    with file_path.open("r", encoding="utf-8") as f:
        return json.load(f)


def write_json(file_path: Path, data: Any) -> None:
    """Writes `data` formatted as JSON to `file_path`."""
    file_path.parent.mkdir(parents=True, exist_ok=True)
    with file_path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def validate_geojson(data: Any) -> None:
    """Validates that `data` conforms to a standard GeoJSON FeatureCollection structure."""
    if not isinstance(data, dict) or data.get("type") != "FeatureCollection":
        raise ValueError("Invalid GeoJSON: root must be a 'FeatureCollection'.")
    if not isinstance(data.get("features"), list):
        raise ValueError("Invalid GeoJSON: 'features' must be a list.")


