"""Seismic Activity 2026: Streamlit dashboard on the gold layer.

Run from the repo root:
    streamlit run dashboard/app.py
"""

import altair as alt
import pandas as pd
import pydeck as pdk
import streamlit as st

import gold

# Palette (dark surface #191919): one blue ramp, lighter = more active.
# Validated as an ordinal ramp with the dataviz palette validator.
BLUE = "#338ced"
TIER_COLORS = {
    "none": "#383838",       # neutral gray: no M4.5+ event
    "low": "#1757ac",
    "medium": "#257de0",
    "high": "#6aabf1",
    "very high": "#b6d5f8",
}
TIERS = list(TIER_COLORS)
TEXT_SECONDARY = "#9c9c9c"
GRID = "#2e2e2e"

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

st.set_page_config(page_title="Seismic Activity 2026", layout="wide")


# ---------- data (cached; each load opens the DB read-only and closes it) ----------

@st.cache_data(ttl=600, show_spinner=False)
def load_overview():
    return gold.overview()


@st.cache_data(ttl=600, show_spinner=False)
def load_grid():
    return gold.grid_cells()


@st.cache_data(ttl=600, show_spinner=False)
def load_daily():
    return gold.daily()


@st.cache_data(ttl=600, show_spinner=False)
def load_magnitudes():
    return gold.magnitude_distribution()


@st.cache_data(ttl=600, show_spinner=False)
def load_largest():
    return gold.largest_earthquakes()


@st.cache_resource(show_spinner="Compiling the dbt risk_screening analysis...")
def load_screening_sql():
    return gold.screening_sql()


@st.cache_data(ttl=600, show_spinner=False)
def screen(lat, lon, radius_km, min_mag):
    return gold.run_screening(load_screening_sql(), lat, lon, radius_km, min_mag)


def axis_style(chart):
    return (
        chart.configure_view(strokeWidth=0)
        .configure_axis(
            gridColor=GRID, domainColor=GRID, tickColor=GRID,
            labelColor=TEXT_SECONDARY, titleColor=TEXT_SECONDARY, labelFontSize=12,
        )
    )


# ---------- header ----------

if not gold.DB_PATH.exists():
    st.error(f"Gold database not found at {gold.DB_PATH}. Run `dbt build` in earthquake_dbt/ first.")
    st.stop()

ov = load_overview()

st.title("Seismic Activity 2026")
st.caption(
    f"USGS earthquakes {ov['first_day']:%d %b %Y} to {ov['last_day']:%d %b %Y} (UTC) · "
    f"{ov['covered_days']} of {ov['n_days']} days covered · gold layer, DuckDB"
)

k1, k2, k3, k4, k5 = st.columns(5)
k1.metric("Earthquakes recorded", f"{ov['event_count']:,}")
k2.metric("M4.5 and above", f"{ov['m45_count']:,}",
          help="Comparable worldwide. Smaller events mostly reflect where sensors are dense.")
k3.metric("Significant", f"{ov['significant_count']:,}", help="USGS significance score of 600 or more.")
k4.metric("Largest", f"M{ov['max_magnitude']:.1f}",
          help=f"{ov['max_magnitude_place']}, {ov['max_magnitude_date']:%d %b %Y}")
k5.metric("Tsunami flags", f"{ov['tsunami_flag_count']:,}",
          help="Events USGS flagged for tsunami information. A flag does NOT mean a tsunami happened.")
st.caption(f"Largest: M{ov['max_magnitude']:.1f}, {ov['max_magnitude_place']}, {ov['max_magnitude_date']:%d %b %Y}")


# ---------- map ----------

st.subheader("Where the Earth was most active")
show_none = st.toggle("Show cells with no M4.5+ event", value=False)

cells = load_grid()
shown = cells if show_none else cells[cells["activity_tier"] != "none"]
shown = shown.assign(
    color=shown["activity_tier"].map(lambda t: list(int(TIER_COLORS[t][i:i + 2], 16) for i in (1, 3, 5)) + [230]),
    # The map is centered on the Pacific. pydeck draws each longitude once, so the
    # Americas (negative longitudes) would land off-screen to the left. Shifting
    # them by +360 draws the Ring of Fire as one band; the tooltip keeps cell_lon.
    map_lon=shown["center_lon"].where(shown["center_lon"] >= -25, shown["center_lon"] + 360),
)

layer = pdk.Layer(
    "ColumnLayer",
    data=shown,
    get_position=["map_lon", "center_lat"],
    get_elevation="count_m45",
    elevation_scale=9000,
    radius=42000,
    get_fill_color="color",
    pickable=True,
    auto_highlight=True,
    extruded=True,
)
deck = pdk.Deck(
    layers=[layer],
    initial_view_state=pdk.ViewState(latitude=20, longitude=150, zoom=1.3, pitch=45, bearing=0),
    map_provider="carto",
    map_style=pdk.map_styles.CARTO_DARK,
    tooltip={
        "html": "<b>{activity_tier}</b> activity<br/>"
                "Cell {cell_lat}, {cell_lon}<br/>"
                "M4.5+ events: <b>{count_m45}</b><br/>"
                "All events: {event_count}<br/>"
                "Largest: M{max_magnitude}",
        "style": {"backgroundColor": "#262626", "color": "#efefef", "fontSize": "13px"},
    },
)
st.pydeck_chart(deck, height=520)

legend = " &nbsp; ".join(
    f"<span style='display:inline-block;width:12px;height:12px;border-radius:3px;"
    f"background:{TIER_COLORS[t]};vertical-align:middle'></span> {t}"
    for t in TIERS if show_none or t != "none"
)
st.markdown(
    f"<div style='color:{TEXT_SECONDARY};font-size:0.9rem'>Column height = M4.5+ events in the "
    f"1°×1° cell · tier: {legend}</div>",
    unsafe_allow_html=True,
)
st.caption("The tier is relative activity in this data, not hazard. It ranks cells on M4.5+ events only, "
           "because counts of small quakes follow sensor density.")

with st.expander("Grid cells as a table"):
    st.dataframe(cells.sort_values("count_m45", ascending=False), hide_index=True, width="stretch")


# ---------- timeline ----------

st.subheader("Earthquakes per day")
measure_label = st.radio("Magnitude", ["M4.5 and above", "All magnitudes"], horizontal=True,
                         label_visibility="collapsed")
measure = "m45_count" if measure_label == "M4.5 and above" else "event_count"

days = load_daily()
hover = alt.selection_point(fields=["event_date"], nearest=True, on="pointerover", empty=False, clear="pointerout")
base = alt.Chart(days).encode(x=alt.X("event_date:T", title=None, axis=alt.Axis(format="%b", tickCount="month", labelAlign="left")))
line = base.mark_line(color=BLUE, strokeWidth=2).encode(
    y=alt.Y(f"{measure}:Q", title=f"{measure_label} per day"),
)
points = base.mark_point(size=80, filled=True, color=BLUE, stroke="#191919", strokeWidth=2).encode(
    y=f"{measure}:Q",
    opacity=alt.condition(hover, alt.value(1), alt.value(0)),
    tooltip=[
        alt.Tooltip("event_date:T", title="Day", format="%a %d %b %Y"),
        alt.Tooltip(f"{measure}:Q", title=measure_label, format=","),
        alt.Tooltip("max_magnitude:Q", title="Largest"),
        alt.Tooltip("max_magnitude_place:N", title="Where"),
    ],
).add_params(hover)
rule = base.mark_rule(color=TEXT_SECONDARY, strokeWidth=1).encode(
    opacity=alt.condition(hover, alt.value(0.6), alt.value(0)),
).transform_filter(hover)
st.altair_chart(axis_style((line + rule + points).properties(height=260)), width="stretch")

uncovered = days[~days["is_covered"]]
if len(uncovered):
    st.warning(f"{len(uncovered)} day(s) have no data (not fetched): "
               + ", ".join(f"{d:%d %b}" for d in uncovered["event_date"]))

with st.expander("Daily numbers as a table"):
    st.dataframe(days, hide_index=True, width="stretch")


# ---------- magnitudes and largest events ----------

left, right = st.columns([2, 3])

with left:
    st.subheader("Magnitude classes")
    mags = load_magnitudes()
    mag_chart = alt.Chart(mags).encode(
        x=alt.X("magnitude_class:N", sort=gold.MAGNITUDE_CLASSES, title=None,
                axis=alt.Axis(labelAngle=0)),
        y=alt.Y("events:Q", scale=alt.Scale(type="log", domainMin=1), title="Earthquakes (log scale)",
                axis=alt.Axis(values=[1, 10, 100, 1000, 10000, 100000], format="~s")),
        tooltip=[alt.Tooltip("magnitude_class:N", title="Class"),
                 alt.Tooltip("events:Q", title="Earthquakes", format=",")],
    )
    # log(0) is undefined, so bars on a log scale need an explicit baseline at 1
    bars = mag_chart.mark_bar(color=BLUE, cornerRadiusTopLeft=4, cornerRadiusTopRight=4,
                              width={"band": 0.6}).encode(y2=alt.datum(1))
    labels = mag_chart.mark_text(dy=-8, color="#efefef", fontSize=12).encode(text=alt.Text("events:Q", format=","))
    st.altair_chart(axis_style((bars + labels).properties(height=300)), width="stretch")
    st.caption("minor < 4 · light 4-4.9 · moderate 5-5.9 · strong 6-6.9 · major 7+. "
               "Log scale: each step up is ~10x fewer quakes.")

with right:
    st.subheader("Largest earthquakes")
    st.dataframe(load_largest(), hide_index=True, width="stretch", height=390)


# ---------- risk screening ----------

st.subheader("Screen a location")
st.caption("Earthquakes within a radius of a point in 2026, using the dbt risk_screening analysis.")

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
              help=f"Based on {int(result['covered_days'])} covered days.")
    s3.metric("Largest", "none" if pd.isna(result["max_magnitude"]) else f"M{result['max_magnitude']:.1f}")
    s4.metric("Significant", f"{int(result['significant_count'])}")
    since = result["days_since_last_event"]
    s5.metric("Days since last", "none in 2026" if pd.isna(since) else f"{int(since)}")

    distribution = pd.DataFrame({
        "class": gold.MAGNITUDE_CLASSES,
        "earthquakes": [int(result[f"{c}_count"]) for c in gold.MAGNITUDE_CLASSES],
    })
    st.dataframe(distribution.set_index("class").T, width="stretch")
    st.caption(f"Rate based on {int(result['covered_days'])} of {int(result['period_days'])} days with data.")


# ---------- limitations ----------

with st.expander("How to read this dashboard", expanded=False):
    st.markdown(
        """
- **Tsunami flag ≠ tsunami.** USGS flags events for tsunami *information*; most flagged events cause none.
- **Small quakes follow sensors.** Dense networks (California, Alaska) record many tiny events that
  would go unrecorded elsewhere. Compare regions with M4.5 and above.
- **Magnitude types differ.** ml, md, mb and mww are measured differently and are not directly comparable.
- **Activity tier is relative, not hazard.** It ranks grid cells within this data only.
- **Region names are a heuristic** taken from the text after the last comma (USGS writes "CA" for California).
"""
    )
