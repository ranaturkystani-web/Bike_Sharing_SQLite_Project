"""Stage 4 - interactive dashboard (Streamlit).

Run from the project root:
    streamlit run stage4_serving/dashboard.py
Then open http://localhost:8501

The dashboard only reads the SQLite database (read-only) and the pipeline tracking
database. Every number comes from a view in stage4_serving/serving_views.sql.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
import metrics as m  # noqa: E402

st.set_page_config(page_title="Bike Sharing Dashboard", page_icon=":bike:", layout="wide")

CITY_SCALE = alt.Scale(domain=m.CITIES, range=[m.CITY_COLORS[c] for c in m.CITIES])
FILL_SCALE = alt.Scale(domain=[0, 100], range=["#cce3fd", "#338ced", "#0e3d7e"])


@st.cache_data(ttl=60, show_spinner=False)
def load(db: str):
    return {
        "kpis": m.city_kpis(db), "timeline": m.city_timeline(db), "stations": m.station_latest(db),
        "quality": m.quality_rates(db), "fresh": m.freshness(db), "conflicts": m.capacity_conflicts(db),
        "top_empty": m.problem_stations(db, "empty"), "top_full": m.problem_stations(db, "full"),
    }


@st.cache_data(ttl=60, show_spinner=False)
def load_runs(meta: str):
    return m.pipeline_runs(meta)


# ---------------------------------------------------------------- sidebar
st.sidebar.title("Bike Sharing")
db_path = str(m.DEFAULT_DB)
meta_path = str(m.DEFAULT_METADATA_DB)
cities = st.sidebar.multiselect("Cities", m.CITIES, default=m.CITIES)
if st.sidebar.button("Refresh data"):
    st.cache_data.clear()
st.sidebar.caption(f"Database: `{Path(db_path).name}` (read-only)")

try:
    data = load(db_path)
except Exception as error:  # database missing or not built yet
    st.error(f"The database is not ready: {error}. Run `python run_pipeline.py` first.")
    st.stop()
runs = load_runs(meta_path)
if not cities:
    st.warning("Choose at least one city in the sidebar.")
    st.stop()

last_job = runs["job_run"].iloc[0] if len(runs["job_run"]) else None
if last_job is not None:
    icon = "OK" if last_job.status == "success" else "PROBLEM"
    st.sidebar.markdown(f"**Last pipeline run:** {icon} {last_job.status}  \n{last_job.finished_at or last_job.started_at}"
                        f"  \n{int(last_job.steps_ok or 0)}/{int(last_job.steps_total or 0)} steps")
else:
    st.sidebar.info("No pipeline run recorded yet.")


def pick(df):
    return df[df.city.isin(cities)]


# ---------------------------------------------------------------- header
st.title("Bike Sharing Dashboard")
st.markdown("**New York (Citi Bike) - Paris (Velib') - Barcelona (Bicing)**")
fr = pick(data["fresh"])
st.caption(" | ".join(
    f"{r.city}: {int(r.snapshots)} snapshots, {r.first_collection_utc[11:16]}-{r.newest_collection_utc[11:16]} UTC "
    f"on {r.newest_collection_utc[:10]}" for r in fr.itertuples()) + " | Source: public GBFS feeds")
if last_job is not None and last_job.status != "success":
    st.error("The last pipeline run did not finish successfully. The numbers below come from the last good build.")

tabs = st.tabs(["Overview", "Trends", "Stations", "Data quality", "Pipeline and lineage", "Definitions"])

# ---------------------------------------------------------------- overview
with tabs[0]:
    k = pick(data["kpis"])
    cols = st.columns(len(k))
    for col, r in zip(cols, k.itertuples()):
        with col:
            st.subheader(r.city)
            st.metric("Bikes available", f"{int(r.bikes_available):,}")
            st.metric("Fill rate", f"{r.fill_pct:.1f}%", help="bikes / (bikes + free docks)")
            a, b = st.columns(2)
            a.metric("Empty stations", f"{r.empty_pct:.1f}%", help=f"{int(r.empty_stations)} stations with no bike")
            b.metric("Full stations", f"{r.full_pct:.1f}%", help=f"{int(r.full_stations)} stations with no free dock")
            st.caption(f"{int(r.stations_in_service):,} of {int(r.stations):,} stations in service")
    long = k.melt(id_vars="city", value_vars=["empty_pct", "full_pct"], var_name="metric", value_name="pct")
    long["metric"] = long.metric.map({"empty_pct": "Empty stations %", "full_pct": "Full stations %"})
    bars = alt.Chart(long).mark_bar(cornerRadiusEnd=4, height=18).encode(
        x=alt.X("pct:Q", title="% of stations in service"),
        y=alt.Y("city:N", title=None, sort=m.CITIES),
        color=alt.Color("city:N", scale=CITY_SCALE, legend=alt.Legend(title="City", orient="top")),
        tooltip=["city", "metric", alt.Tooltip("pct:Q", format=".1f")])
    labels = bars.mark_text(align="left", dx=4, color="#191919").encode(text=alt.Text("pct:Q", format=".1f"))
    st.altair_chart((bars + labels).properties(height=130).facet(column=alt.Column("metric:N", title=None)),
                    width="content")
    with st.expander("Table view"):
        st.dataframe(k, hide_index=True, width="stretch")

# ---------------------------------------------------------------- trends
with tabs[1]:
    choice = st.radio("Measure", ["Fill rate %", "Empty stations %", "Full stations %", "Bikes available"],
                      horizontal=True)
    column = {"Fill rate %": "fill_pct", "Empty stations %": "empty_pct", "Full stations %": "full_pct",
              "Bikes available": "bikes_available"}[choice]
    tl = pick(data["timeline"])
    hover = alt.selection_point(fields=["collected_at"], nearest=True, on="pointerover", empty=False)
    base = alt.Chart(tl).encode(
        x=alt.X("collected_at:T", title="Collection time (UTC)", axis=alt.Axis(format="%H:%M")),
        y=alt.Y(f"{column}:Q", title=choice),
        color=alt.Color("city:N", scale=CITY_SCALE, legend=alt.Legend(title="City", orient="top")))
    lines = base.mark_line(strokeWidth=2, point=alt.OverlayMarkDef(size=60, filled=True, stroke="white", strokeWidth=1.5))
    rule = alt.Chart(tl).mark_rule(color="#999").encode(
        x="collected_at:T",
        tooltip=[alt.Tooltip("city:N"), alt.Tooltip("collected_at:T", format="%H:%M", title="time (UTC)"),
                 alt.Tooltip(f"{column}:Q", title=choice)]).add_params(hover).transform_filter(hover)
    st.altair_chart((lines + rule).properties(height=380), width="stretch")
    st.caption("Snapshots are not evenly spaced: there is no data between about 02:45 and 08:45 UTC.")
    with st.expander("Table view"):
        st.dataframe(tl.assign(collected_at=tl.collected_at.dt.strftime("%Y-%m-%d %H:%M")), hide_index=True,
                     width="stretch")

# ---------------------------------------------------------------- stations
with tabs[2]:
    city = st.selectbox("City", cities)
    stl = data["stations"][(data["stations"].city == city) & (data["stations"].in_service == 1)].copy()
    stl["fill_pct"] = (stl.fill_ratio * 100).round(1)
    show = st.radio("Show", ["All stations", "Only empty", "Only full"], horizontal=True)
    if show == "Only empty":
        stl = stl[stl.is_empty == 1]
    elif show == "Only full":
        stl = stl[stl.is_full == 1]
    lat0 = float(stl.latitude.mean()) if len(stl) else 0
    stations_map = alt.Chart(stl).mark_circle(size=40, stroke="white", strokeWidth=0.5, opacity=0.9).encode(
        longitude="longitude:Q", latitude="latitude:Q",
        color=alt.Color("fill_pct:Q", scale=FILL_SCALE, title="Fill rate %"),
        tooltip=["name", "station_id", "capacity", "bikes_available", "docks_available",
                 alt.Tooltip("fill_pct:Q", title="fill %")]).project(type="mercator").properties(height=520)
    left, right = st.columns([1, 1])
    left.altair_chart(stations_map, width="stretch")
    with right:
        st.markdown(f"**{len(stl):,} stations** shown")
        search = st.text_input("Search a station by name")
        table = stl[["name", "capacity", "bikes_available", "docks_available", "fill_pct"]].rename(
            columns={"name": "Station", "capacity": "Cap.", "bikes_available": "Bikes",
                     "docks_available": "Docks", "fill_pct": "Fill %"})
        if search:
            table = table[table.Station.str.contains(search, case=False, na=False)]
        st.dataframe(table.sort_values("Fill %"), hide_index=True, width="stretch", height=420,
                     column_config={"Station": st.column_config.TextColumn(width="medium")})
    a, b = st.columns(2)
    a.markdown("**Most often empty during the day**")
    a.dataframe(data["top_empty"][data["top_empty"].city == city][["name", "times", "snapshots_in_service", "share_pct"]]
                .rename(columns={"times": "times empty", "snapshots_in_service": "snapshots", "share_pct": "share %"}),
                hide_index=True, width="stretch")
    b.markdown("**Most often full during the day**")
    b.dataframe(data["top_full"][data["top_full"].city == city][["name", "times", "snapshots_in_service", "share_pct"]]
                .rename(columns={"times": "times full", "snapshots_in_service": "snapshots", "share_pct": "share %"}),
                hide_index=True, width="stretch")

# ---------------------------------------------------------------- quality
with tabs[3]:
    q = pick(data["quality"])
    rates = q.melt(id_vars="city", value_vars=["capacity_exceeded_pct", "last_reported_86400_pct", "not_installed_pct",
                                               "stale_status_feed_pct", "feed_time_ahead_pct"],
                   var_name="flag", value_name="pct")
    rates["flag"] = rates.flag.str.replace("_pct", "").str.replace("_", " ")
    st.altair_chart(alt.Chart(rates).mark_bar(cornerRadiusEnd=3, height=10).encode(
        x=alt.X("pct:Q", title="% of status rows with this flag"), y=alt.Y("city:N", title=None, sort=m.CITIES),
        color=alt.Color("city:N", scale=CITY_SCALE, legend=None),
        row=alt.Row("flag:N", title=None, header=alt.Header(labelAngle=0, labelAlign="left")),
        tooltip=["city", "flag", alt.Tooltip("pct:Q", format=".2f")]).properties(height=60, width=520))
    st.dataframe(q, hide_index=True, width="stretch")
    st.markdown("**Readings above capacity** (kept and flagged, not deleted)")
    cc = pick(data["conflicts"])
    st.dataframe(cc, hide_index=True, width="stretch", height=300)
    st.caption("Flags are explained in DATA_DICTIONARY.md. 'stale status feed' = feed older than its own TTL; "
               "'feed time ahead' = provider clock ahead of the collector.")

# ---------------------------------------------------------------- pipeline + lineage
with tabs[4]:
    if not len(runs["job_run"]):
        st.info("No tracking data yet. Run `python run_pipeline.py`.")
    else:
        st.markdown("**Recent pipeline runs**")
        st.dataframe(runs["job_run"], hide_index=True, width="stretch")
        st.markdown(f"**Steps of the last run** (`{last_job.run_id}`)")
        st.dataframe(runs["step_run"], hide_index=True, width="stretch")
        ds = runs["dataset_version"].copy()
        ds["sha256"] = ds.sha256.str[:12]
        ds["columns"] = ds["columns"].map(lambda c: len(json.loads(c)) if isinstance(c, str) else None)
        st.markdown("**Datasets read and written by the last run** (rows, number of columns, first 12 characters of SHA-256)")
        st.dataframe(ds[["step", "role", "dataset", "kind", "rows", "columns", "sha256", "modified_at"]],
                     hide_index=True, width="stretch")

        def short(name: str) -> str:
            return name.split("#")[-1] if name.startswith("sqlite:") else name.split("/")[-1] or name

        edges = runs["dataset_version"]
        dot = ['digraph G { rankdir=LR; node [shape=box, style="rounded,filled", fillcolor="#f2f7f7", fontsize=10];']
        steps = edges.step.unique()
        for s in steps:
            dot.append(f'"{s}" [shape=ellipse, fillcolor="#0E6B6B", fontcolor="white"];')
        for r in edges.itertuples():
            if r.dataset.startswith("sqlite:") and "vw_" in r.dataset and r.role == "input" and r.step != "4_build_analytics":
                continue
            a, b = (short(r.dataset), r.step) if r.role == "input" else (r.step, short(r.dataset))
            dot.append(f'"{a}" -> "{b}";')
        dot.append("}")
        st.markdown("**Dataset lineage of the last run** (box = dataset, oval = step)")
        st.graphviz_chart("\n".join(dict.fromkeys(dot)), width="stretch")
        st.markdown("**Column lineage** (from the GBFS field to the dashboard number)")
        term = st.text_input("Filter columns", "")
        cl = runs["column_lineage"]
        if term:
            cl = cl[cl.apply(lambda r: term.lower() in " ".join(map(str, r.values)).lower(), axis=1)]
        st.dataframe(cl, hide_index=True, width="stretch")

# ---------------------------------------------------------------- definitions
with tabs[5]:
    st.dataframe(pd.DataFrame(m.METRICS, columns=["Metric", "SQL source", "Formula", "Meaning"]),
                 hide_index=True, width="stretch")
    st.markdown("**Limits of this analysis**")
    for item in m.LIMITS:
        st.markdown(f"- {item}")
