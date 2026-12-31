"""Seismic Activity 2026: Streamlit dashboard on the gold layer.

The top of the page is one interactive component (dashboard/component/): a 3D
globe with search, layers, filters, details and location screening. It is a
Streamlit components-v2 component, so it talks back to Python: when someone
selects a place, the component sends a `screen` request, and the callback below
answers it with the dbt risk_screening SQL. Everything else runs in the browser.

Run from the repo root:
    streamlit run dashboard/app.py
"""

import importlib
import math
from pathlib import Path

import streamlit as st

import gold
import places


# Streamlit Cloud pulls new commits without restarting Python: this script
# reruns with the new code, but modules it imported stay as they were. Reload
# our own modules when their file changes, so a deploy never mixes new
# component files with old data code.
@st.cache_resource
def _fresh(module_name: str, mtime: float):
    return importlib.reload(importlib.import_module(module_name))


gold = _fresh("gold", Path(gold.__file__).stat().st_mtime)
places = _fresh("places", Path(places.__file__).stat().st_mtime)
city_records = places.city_records

COMPONENT_DIR = Path(__file__).with_name("component")
COMPONENT_FILES = ("globe.html", "globe.css", "globe.js")

st.set_page_config(page_title="Seismic Activity 2026", layout="wide", initial_sidebar_state="collapsed")

st.markdown(
    """
<style>
  header[data-testid="stHeader"] { display: none; }
  .block-container, [data-testid="stMainBlockContainer"] { padding: 12px 14px 2rem; max-width: 100%; }
  [data-testid="stApp"] { background: #04060b; }
  .section-title {
      font-size: 11px; font-weight: 600; letter-spacing: 0.12em; text-transform: uppercase;
      color: #9c9c9c; display: flex; align-items: center; gap: 8px; margin: 18px 0 6px;
  }
  .section-title::before {
      content: ""; width: 6px; height: 6px; border-radius: 50%; background: #338ced; box-shadow: 0 0 8px #338ced;
  }
</style>
""",
    unsafe_allow_html=True,
)


# ---------- the component ----------

@st.cache_resource
def globe_component(files_mtime: float):
    """Register the component once (re-registered only when its files change)."""
    html, css, js = ((COMPONENT_DIR / name).read_text(encoding="utf-8") for name in COMPONENT_FILES)
    return st.components.v2.component("seismic_globe", html=html, css=css, js=js, isolate_styles=False)


def component_mtime() -> float:
    return max((COMPONENT_DIR / name).stat().st_mtime for name in COMPONENT_FILES)


# ---------- data (cached; each load opens the DB read-only and closes it) ----------

@st.cache_data(ttl=600, show_spinner="Loading the gold layer…")
def load_static(data_key: float) -> dict:
    # data_key is part of the cache key: new data or new gold.py code reloads it
    return gold.globe_payload()


@st.cache_data(ttl=600, show_spinner=False)
def load_tables(data_key: float) -> dict:
    return {
        "largest": gold.largest_earthquakes(20),
        "regions": gold.top_regions(30),
        "monthly": gold.monthly(),
        "daily": gold.daily(),
        "cells": gold.grid_cells().sort_values("count_m45", ascending=False),
    }


@st.cache_resource(show_spinner="Compiling the dbt risk_screening analysis…")
def load_screening_sql() -> str:
    return gold.screening_sql()


def _clean(value):
    """NaN/NumPy -> JSON-friendly Python values."""
    if value is None:
        return None
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


@st.cache_data(ttl=600, show_spinner=False)
def screen(lat: float, lon: float, radius_km: float, min_mag: float, db_mtime: float) -> dict:
    row = gold.run_screening(load_screening_sql(), lat, lon, radius_km, min_mag)
    return {k: _clean(v) for k, v in row.items()}


def on_screen_request() -> None:
    """Answer the component's `screen` trigger before the page renders again."""
    request = st.session_state["globe"].get("screen")
    if not request:
        return
    answer = {
        "request_id": request["request_id"],
        "lat": float(request["lat"]),
        "lon": float(request["lon"]),
        "radius_km": float(request["radius_km"]),
        "min_mag": float(request["min_mag"]),
        "label": str(request.get("label", ""))[:120],
    }
    try:
        answer["result"] = screen(answer["lat"], answer["lon"], answer["radius_km"], answer["min_mag"],
                                  gold.DB_PATH.stat().st_mtime)
    except Exception as error:  # DB locked by a running dbt build, dbt not runnable, ...
        answer["error"] = str(error)
    st.session_state["screening"] = answer


# ---------- page ----------

if not gold.DB_PATH.exists():
    st.error(
        f"No gold database: neither {gold.LOCAL_DB_PATH} nor the snapshot {gold.SNAPSHOT_DB_PATH}. "
        "Run `dbt build` in earthquake_dbt/ (and dashboard/snapshot.py for the snapshot)."
    )
    st.stop()

# the cache key covers both the data and the code that shapes it: a new dbt
# build OR a change to gold.py gives fresh results at once (a code-only
# redeploy used to keep serving the previous payload until the TTL ran out)
data_key = max(gold.DB_PATH.stat().st_mtime, Path(gold.__file__).stat().st_mtime)
globe = globe_component(component_mtime())
globe(
    key="globe",
    data={
        "version": f"{data_key}",
        "static": load_static(data_key),
        "cities": city_records(),
        "screening": st.session_state.get("screening"),
    },
    on_screen_change=on_screen_request,
)

# ---------- tables (every number on the globe, readable without a mouse) ----------

st.markdown("<div class='section-title'>Data behind the globe</div>", unsafe_allow_html=True)
tables = load_tables(data_key)
t1, t2, t3, t4, t5 = st.tabs(["Largest earthquakes", "Regions", "Months", "Days", "Grid cells"])
with t1:
    st.dataframe(tables["largest"], hide_index=True, width="stretch")
with t2:
    st.dataframe(tables["regions"], hide_index=True, width="stretch")
with t3:
    st.dataframe(tables["monthly"], hide_index=True, width="stretch")
with t4:
    st.dataframe(tables["daily"], hide_index=True, width="stretch")
with t5:
    st.dataframe(tables["cells"], hide_index=True, width="stretch")

with st.expander("How to use and read this dashboard"):
    st.markdown(
        """
**Use it**
- **Search** (press `/`): a city, a region, `M7` for the largest earthquakes, or coordinates like `35.6, 139.7`.
- **Click anywhere on the globe** to screen that point; drag the radius and pick a minimum magnitude in the card.
- **Click a column or a dot** for its details; the card links to the USGS event page.
- **Hotspots / Earthquakes** switches between 1°×1° cells and individual M4.5+ earthquakes;
  click a month in the timeline to see only that month.
- Buttons on the right of the globe: zoom, reset, pause rotation, satellite map, hide panels. `Esc` closes cards.

**Read it carefully**
- **Tsunami flag ≠ tsunami.** USGS flags events for tsunami *information*; most flagged events cause none.
- **Small quakes follow sensors.** Dense networks (California, Alaska) record many tiny events that would go
  unrecorded elsewhere. That is why the globe, the ranking and the trend use M4.5 and above.
- **Magnitude types differ.** ml, md, mb and mww are measured differently and are not directly comparable.
- **Activity tier is relative, not hazard.** It ranks grid cells within this data only.
- **Region names are a heuristic** from the text after the last comma (USGS writes "CA" for California);
  a region's search point is the center of its earthquakes.
"""
    )
