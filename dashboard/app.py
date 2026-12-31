"""Seismic Activity 2026: Streamlit dashboard on the gold layer.

The top of the page is one HTML view (dashboard/globe.html): a 3D globe with
glass panels on top of it. Streamlit cannot place widgets over a map, so the
view is plain HTML/JS, filled with the gold data as JSON. Below it, the
location screening and the data tables are normal Streamlit widgets.

Run from the repo root:
    streamlit run dashboard/app.py
"""

from pathlib import Path

import pandas as pd
import streamlit as st

import gold

GLOBE_HTML = Path(__file__).with_name("globe.html")
GLOBE_HEIGHT = 860

PRESETS = {
    "Tokyo, Japan": (35.68, 139.69),
    "Anchorage, Alaska": (61.22, -149.90),
    "Adak, Aleutian Islands": (51.88, -176.66),
    "Los Angeles, California": (34.05, -118.24),
    "Santiago, Chile": (-33.45, -70.67),
    "Jakarta, Indonesia": (-6.21, 106.85),
    "Istanbul, Turkey": (41.01, 28.98),
    "Cairo, Egypt": (30.04, 31.24),
    "Custom": None,
}

st.set_page_config(page_title="Seismic Activity 2026", layout="wide", initial_sidebar_state="collapsed")

# Page chrome: full-width, no Streamlit header, glass look for the widgets below the globe.
st.markdown(
    """
<style>
  header[data-testid="stHeader"] { display: none; }
  .block-container, [data-testid="stMainBlockContainer"] {
      padding: 0.6rem 1.2rem 2rem; max-width: 100%;
  }
  [data-testid="stApp"] {
      background: radial-gradient(ellipse at 50% 0%, #0b1322 0%, #04060b 60%);
  }
  [data-testid="stVerticalBlockBorderWrapper"]:has(> div > [data-testid="stVerticalBlock"]) {
      background: rgba(16, 22, 34, 0.62);
      border: 1px solid rgba(140, 180, 255, 0.14) !important;
      border-radius: 14px;
  }
  [data-testid="stMetricValue"] { font-weight: 650; }
  h2, h3 { letter-spacing: 0.02em; }
  .section-title {
      font-size: 11px; font-weight: 600; letter-spacing: 0.12em; text-transform: uppercase;
      color: #9c9c9c; display: flex; align-items: center; gap: 8px; margin: 2px 0 6px;
  }
  .section-title::before {
      content: ""; width: 6px; height: 6px; border-radius: 50%;
      background: #338ced; box-shadow: 0 0 8px #338ced;
  }
</style>
""",
    unsafe_allow_html=True,
)


# ---------- data (cached; each load opens the DB read-only and closes it) ----------

@st.cache_data(ttl=600, show_spinner=False)
def load_globe_html(template_mtime: float) -> str:
    # template_mtime is part of the cache key: editing globe.html shows up at once
    return GLOBE_HTML.read_text(encoding="utf-8").replace("__DATA__", gold.globe_payload())


@st.cache_data(ttl=600, show_spinner=False)
def load_tables():
    return {
        "largest": gold.largest_earthquakes(),
        "regions": gold.top_regions(20),
        "monthly": gold.monthly(),
        "daily": gold.daily(),
        "cells": gold.grid_cells().sort_values("count_m45", ascending=False),
    }


@st.cache_resource(show_spinner="Compiling the dbt risk_screening analysis...")
def load_screening_sql():
    return gold.screening_sql()


@st.cache_data(ttl=600, show_spinner=False)
def screen(lat, lon, radius_km, min_mag):
    return gold.run_screening(load_screening_sql(), lat, lon, radius_km, min_mag)


def section(title: str) -> None:
    st.markdown(f"<div class='section-title'>{title}</div>", unsafe_allow_html=True)


if not gold.DB_PATH.exists():
    st.error(f"Gold database not found at {gold.DB_PATH}. Run `dbt build` in earthquake_dbt/ first.")
    st.stop()


# ---------- the globe view ----------

# Database text (USGS place names) reaches this page only inside escaped JSON
# (gold.globe_payload) and is rendered with esc() / textContent, never as raw HTML.
st.iframe(load_globe_html(GLOBE_HTML.stat().st_mtime), height=GLOBE_HEIGHT)


# ---------- risk screening ----------

with st.container(border=True):
    section("Screen a location · earthquakes within a radius in 2026")

    c1, c2, c3, c4, c5 = st.columns([2, 1, 1, 1, 1])
    preset = c1.selectbox("Location", list(PRESETS))
    default_lat, default_lon = PRESETS[preset] or (30.04, 31.24)
    lat = c2.number_input("Latitude", -90.0, 90.0, default_lat, step=0.1, format="%.2f",
                          key=f"lat_{preset}", disabled=preset != "Custom")
    lon = c3.number_input("Longitude", -180.0, 180.0, default_lon, step=0.1, format="%.2f",
                          key=f"lon_{preset}", disabled=preset != "Custom")
    radius_km = c4.number_input("Radius (km)", 10, 2000, 300, step=50)
    min_mag = c5.number_input("Min magnitude", -2.0, 9.0, 4.5, step=0.5, format="%.1f")

    try:
        result = screen(lat, lon, radius_km, min_mag)
    except Exception as error:  # dbt not runnable, DB locked by a running dbt build, ...
        st.error(f"Screening failed: {error}")
    else:
        s1, s2, s3, s4, s5 = st.columns(5)
        s1.metric("Earthquakes", f"{int(result['event_count']):,}")
        rate = result["annual_rate"]
        s2.metric("Per year", "n/a" if pd.isna(rate) else f"{rate:,.1f}",
                  help=f"Based on {int(result['covered_days'])} days with data.")
        s3.metric("Largest", "none" if pd.isna(result["max_magnitude"]) else f"M{result['max_magnitude']:.1f}")
        s4.metric("Significant", f"{int(result['significant_count'])}")
        since = result["days_since_last_event"]
        s5.metric("Days since last", "none in 2026" if pd.isna(since) else f"{int(since)}")

        distribution = pd.DataFrame({
            "class": gold.MAGNITUDE_CLASSES,
            "earthquakes": [int(result[f"{c}_count"]) for c in gold.MAGNITUDE_CLASSES],
        })
        st.dataframe(distribution.set_index("class").T, width="stretch")
        st.caption(f"Rate based on {int(result['covered_days'])} of {int(result['period_days'])} days with data. "
                   "Same SQL as the dbt analysis earthquake_dbt/analyses/risk_screening.sql.")


# ---------- tables (the globe view's numbers, readable without a mouse) ----------

tables = load_tables()
with st.container(border=True):
    section("Data behind the view")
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


# ---------- limitations ----------

with st.expander("How to read this dashboard"):
    st.markdown(
        """
- **Tsunami flag ≠ tsunami.** USGS flags events for tsunami *information*; most flagged events cause none.
- **Small quakes follow sensors.** Dense networks (California, Alaska) record many tiny events that
  would go unrecorded elsewhere. That is why the globe, the ranking and the trend use M4.5 and above.
- **Magnitude types differ.** ml, md, mb and mww are measured differently and are not directly comparable.
- **Activity tier is relative, not hazard.** It ranks grid cells within this data only.
- **Region names are a heuristic** taken from the text after the last comma (USGS writes "CA" for California).
"""
    )
