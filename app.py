import argparse
import html
import os
from pathlib import Path
from typing import Any

import folium
import requests
import streamlit as st
import streamlit.components.v1 as components
from folium.plugins import MarkerCluster

from registry import CATEGORIES, QUESTIONS, SERVICES
from utils import load_json

# --- Constants ---

DEFAULT_CENTER = [48.5, 10.5]
DEFAULT_ZOOM = 6

FILTERS = {"Alle": None, **{c.name: c.key for c in CATEGORIES.values()}}
LABELS = {s.key: s.name for s in SERVICES.values()}
COLORS = {k: c.color for k, c in CATEGORIES.items()} | {"both": "#8e44ad"}
TRI = {True: "ja", False: "nein", None: "-"}

PAGE_CSS = """<style>
.block-container { padding-top: 1rem; padding-bottom: 1rem; }
@media (max-width: 720px) { .block-container { padding-left: .6rem; padding-right: .6rem; } }
</style>"""

IFRAME_CSS = """<style>
html, body { margin: 0; height: 100%; }
body > div, body > div > div { height: 100% !important; padding-bottom: 0 !important; }
</style>"""


# --- Data Validation ---

def passes_sanity_check(feature: dict[str, Any]) -> bool:
    """Validates a feature's services and self-pay flags against regex rules.

    Resets invalid `offered` or `self_pay` values to `None` if their evidence fails
    regex matching. Returns `True` if at least one valid offered service remains.
    """
    self_pay_regex = QUESTIONS["self_pay"].regex
    has_valid_service = False

    for svc, sub in feature.get("properties", {}).get("services", {}).items():
        if not isinstance(sub, dict):
            continue

        offered = sub.get("offered")
        if not isinstance(offered, dict) or offered.get("value") is not True:
            continue

        if svc in SERVICES and not SERVICES[svc].regex.findall(offered.get("evidence") or ""):
           offered["value"] = None
           continue

        self_pay = sub.get("self_pay")
        if self_pay_regex and isinstance(self_pay, dict) and self_pay.get("value") is True:
            if not self_pay_regex.findall(self_pay.get("evidence") or ""):
                self_pay["value"] = None

        has_valid_service = True

    return has_valid_service

@st.cache_data
def load_providers(data_path: Path, api_url: str,  show_all: bool = False) -> list[dict[str, Any]]:
    """Fetches GeoJSON provider features from the API or a local file and filters them.

    Returns all features when `show_all` is `True`; otherwise filters out entries
    that fail `passes_sanity_check`.
    """
    if api_url:
        r = requests.get(f"{api_url.rstrip('/')}/providers", params={"limit": 2000}, timeout=10)
        r.raise_for_status()
        features = r.json()["features"]
    else:
        features = load_json(data_path)["features"]
    
    if show_all:
        return features

    return [f for f in features if passes_sanity_check(f)]


def is_visible(props: dict[str, Any], category: str | None, show_all: bool = False) -> bool:
    """Determines whether a provider should be displayed based on category and service criteria.
    Requires offered body composition for 'dexa' or self-pay blood tests for 'lab' unless `show_all` is enabled.
    """
    cats = props.get("categories") or []
    if category and category not in cats:
        return False

    if show_all:
        return True

    services = props.get("services") or {}

    dexa_ok = False
    if "dexa" in cats:
        bc = services.get("body_composition") or {}
        dexa_ok = (bc.get("offered") or {}).get("value") is True

    lab_ok = False
    if "lab" in cats:
        bt = services.get("blood_test") or {}
        offered = (bt.get("offered") or {}).get("value") is True
        self_pay = (bt.get("self_pay") or {}).get("value") is True or props.get("self_pay") is True
        lab_ok = offered and self_pay

    return dexa_ok or lab_ok


# --- Map & HTML Builders ---

def row(icon: str, text: str) -> str:
    """Renders an HTML grid row pairing an icon with formatted text."""
    return f'<div style="display:grid;grid-template-columns:20px 1fr;margin-bottom:2px"><span>{icon}</span><div>{text}</div></div>'


def popup_html(p: dict[str, Any], show_all: bool = False) -> str:
    """Builds the HTML popup card displaying a provider's address, services, prices, and evidence."""
    esc = html.escape
    a = p.get("address") or {}
    street = " ".join(filter(None, [a.get("street"), a.get("housenumber")]))
    town = " ".join(filter(None, [a.get("postcode"), a.get("city")]))
    addr = ", ".join(filter(None, [esc(street), esc(town)])) or "-"

    header = [f"<b style='font-size:1.1em'>{esc(p.get('name') or '-')}</b><div style='font-size:0.85em;color:#555;margin:4px 0 8px'>", row("📍", addr)]
    if p.get("website"):
        header.append(row("🌐", f'<a href="{esc(p["website"], quote=True)}" target="_blank" rel="noopener noreferrer">Link zur Webseite</a>'))
    header.append("</div>")

    svc_items, sp_values, sp_evidences = [], [], []
    if p.get("self_pay") is not None:
        sp_values.append(p["self_pay"])

    for k, s in (p.get("services") or {}).items():
        if not isinstance(s, dict):
            continue
        offered = s.get("offered") or {}
        val = offered.get("value")

        # Include all entries when show_all is active
        if val is True or show_all:
            # Append price directly to the service name (e.g., "Blutuntersuchung: 57 EUR")
            pr = s.get("price") or {}
            pr_val = pr.get("value")
            price_suffix = f"<div>{pr_val:g} {esc(str(pr.get('currency') or 'EUR'))}" if isinstance(pr_val, (int, float)) and pr_val > 0 else ""

            ev_lines = []
            if offered.get("evidence"):
                ev_lines.append(f"„{esc(offered['evidence'])}“")
            if pr.get("evidence") and (price_suffix or show_all):
                ev_lines.append(f"„{esc(pr['evidence'])}“")

            ev_html = f'<div style="font-size:0.85em;color:#666;font-style:italic">{"<br>".join(ev_lines)}</div>' if ev_lines else ""
            status_suffix = f" ({TRI[val]})" if show_all else ""
            svc_items.append(f"{esc(LABELS.get(k, k))}{price_suffix}{status_suffix}{ev_html}")

            sp = s.get("self_pay") or {}
            if sp.get("value") is not None:
                sp_values.append(sp["value"])
            if sp.get("evidence") and (sp.get("value") is True or show_all):
                sp_evidences.append(f'„{esc(sp["evidence"])}“')

    # Determine overall self-pay status (True > False > None)
    sp_status = True if True in sp_values else (False if False in sp_values else None)

    svcs = "<br>".join(svc_items) or "-"
    sp_ev_html = f'<div style="font-size:0.85em;color:#666;font-style:italic">{"<br>".join(sp_evidences)}</div>' if sp_evidences else ""

    details = (
        '<div style="display:grid;grid-template-columns:auto 1fr;gap:4px 8px;font-size:0.9em;border-top:1px solid #eee;padding-top:6px">'
        f"<b>Leistungen:</b><div>{svcs}</div>"
        f"<b>Selbstzahlung:</b><div>{TRI[sp_status]}{sp_ev_html}</div>"
        "</div>"
    )

    content = "".join(header) + details
    return f'<div style="max-height:240px;overflow-y:auto;padding-right:6px">{content}</div>'


def build_map(features: list[dict[str, Any]], show_all: bool = False) -> tuple[folium.Map, int]:
    """Creates a clustered Folium map with color-coded circle markers for all given features.
    Automatically fits the map bounds to the plotted points and returns the map and marker count.
    """
    m = folium.Map(location=DEFAULT_CENTER, zoom_start=DEFAULT_ZOOM, zoom_snap=0.5, zoom_delta=0.5)
    cluster = MarkerCluster().add_to(m)
    points: list[list[float]] = []

    for f in features:
        p = f["properties"]
        lon, lat = f["geometry"]["coordinates"]
        points.append([lat, lon])

        cats = p.get("categories", [])
        color = COLORS["both"] if len(cats) > 1 else COLORS.get(cats[0], "#3388ff")

        folium.CircleMarker(
            [lat, lon],
            radius=6,
            color=color,
            fill=True,
            fill_opacity=0.8,
            tooltip=p.get("name") or "-",
            popup=folium.Popup(popup_html(p, show_all=show_all), max_width=300)
        ).add_to(cluster)

    if points:
        m.fit_bounds(points, max_zoom=13)

    return m, len(points)


# --- UI Rendering ---

def configure_page() -> None:
    """Configures Streamlit page metadata, custom CSS layout, and the main title."""
    st.set_page_config(page_title="Karte", layout="wide")
    st.markdown(PAGE_CSS, unsafe_allow_html=True)
    st.title("Karte")


def render_filters() -> tuple[str | None, bool]:
    """Renders the horizontal category radio filter and returns the selected category key."""
    col1, _ = st.columns([2, 3])
    choice = col1.radio("Anzeigen", list(FILTERS), horizontal=True)
    return FILTERS[choice]


def main() -> None:
    p = argparse.ArgumentParser(description="Visualize classified GeoJSON providers on a map.")
    p.add_argument("--data", type=Path, default=Path(os.getenv("DATA", "map.geojson")), help="GeoJSON file name")
    p.add_argument("-d", "--dir", type=Path, default=Path("data"), help="Base directory for files")
    p.add_argument("--api-url", type=str, default=os.getenv("API_URL", ""), help="Optional backend API URL")
    p.add_argument("--height", type=int, default=500, help="Map height in pixels")
    p.add_argument("--all", action="store_true", help="Show all results including value=False and value=None")
    args, _ = p.parse_known_args()

    configure_page()
    category = render_filters()

    data_path = args.dir / args.data
    all_providers = load_providers(data_path, args.api_url, show_all=args.all)
    filtered = [f for f in all_providers if is_visible(f["properties"], category, show_all=args.all)]

    folium_map, count = build_map(filtered)
    st.caption(f"{count} Standorte")
    components.html(IFRAME_CSS + folium_map._repr_html_(), height=args.height)


if __name__ == "__main__":
    main()

