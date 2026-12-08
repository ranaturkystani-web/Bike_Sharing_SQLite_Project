"""Stage 4 - build the analytics outputs from the database.

Outputs (stage4_output/):
    charts/*.png             Matplotlib charts
    metrics/*.csv            the tables behind every chart and KPI
    analytics_report.html    one self-contained report (open in any browser)
    serving_manifest.json    what was built, from which views, and when

Run: python stage4_serving/build_analytics.py
"""
from __future__ import annotations

import argparse
import base64
import html
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import metrics as m  # noqa: E402

TEXT, TEXT2, GRID = "#191919", "#666666", "#e6e6e6"
BLUE_RAMP = LinearSegmentedColormap.from_list(
    "blue", ["#cce3fd", "#84b9f3", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"])

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "text.color": TEXT,
    "axes.edgecolor": "#bdbdbd", "axes.labelcolor": TEXT2, "axes.titlesize": 12,
    "axes.titleweight": "bold", "axes.titlelocation": "left", "axes.titlecolor": TEXT,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
    "grid.color": GRID, "grid.linewidth": 0.8, "xtick.color": TEXT2, "ytick.color": TEXT2,
    "legend.frameon": False, "axes.axisbelow": True, "figure.dpi": 100, "savefig.dpi": 200, "savefig.bbox": "tight",
})


def _save(fig, path: Path, source: str):
    fig.text(0.0, -0.02, f"Source: {source}", fontsize=8, color=TEXT2, ha="left", va="top",
             transform=fig.transFigure)
    fig.savefig(path)
    plt.close(fig)


GAP = 2  # hours; a longer gap between snapshots is drawn dotted (no data in between)


def plot_series(ax, d, col, city, ms=5):
    """Solid line between close snapshots, dotted line across long gaps, white-ringed markers."""
    color = m.CITY_COLORS[city]
    x, y = list(d.collected_at), list(d[col])
    for i in range(1, len(x)):
        long_gap = (x[i] - x[i - 1]).total_seconds() / 3600 > GAP
        ax.plot(x[i - 1:i + 1], y[i - 1:i + 1], color=color, lw=1.4 if long_gap else 2,
                ls=":" if long_gap else "-")
    ax.plot(x, y, ls="none", marker="o", ms=ms, color=color, markeredgecolor="white",
            markeredgewidth=1.2)


def city_legend(ax, **kw):
    from matplotlib.lines import Line2D
    handles = [Line2D([], [], color=m.CITY_COLORS[c], lw=2, marker="o", ms=5, markeredgecolor="white",
                      label=c) for c in m.CITIES]
    ax.legend(handles=handles, **kw)


def time_axis(ax):
    ax.xaxis.set_major_locator(mdates.HourLocator(byhour=range(0, 24, 3), tz=timezone.utc))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M", tz=timezone.utc))
    ax.set_xlabel("Collection time (UTC) - dotted line: no data collected in between")


def chart_fill_timeline(tl, out):
    fig, ax = plt.subplots(figsize=(8.5, 4.2))
    for city in m.CITIES:
        d = tl[tl.city == city]
        plot_series(ax, d, "fill_pct", city)
        last = d.iloc[-1]
        ax.annotate(f"{city}  {last.fill_pct:.1f}%", (last.collected_at, last.fill_pct), xytext=(8, 0),
                    textcoords="offset points", va="center", fontsize=9, color=TEXT)
    ax.set_ylim(0, 70)
    ax.set_ylabel("Fill rate (%)  = bikes / (bikes + free docks)")
    ax.set_title("How full each system was during 29 Nov 2026")
    time_axis(ax)
    city_legend(ax, loc="lower left", ncols=3)
    ax.margins(x=0.02)
    fig.subplots_adjust(right=0.82)
    _save(fig, out, "vw_s4_city_timeline")


def chart_empty_full_timeline(tl, out):
    fig, axes = plt.subplots(1, 2, figsize=(9.5, 4.0), sharey=True)
    for ax, col, title in ((axes[0], "empty_pct", "Empty stations (no bike to take)"),
                           (axes[1], "full_pct", "Full stations (no dock to return)")):
        for city in m.CITIES:
            d = tl[tl.city == city]
            plot_series(ax, d, col, city, ms=4)
        ax.set_title(title, fontsize=11)
        time_axis(ax)
        ax.set_xlabel("Collection time (UTC)")
        ax.set_ylim(0, 14)
    axes[0].set_ylabel("% of stations in service")
    city_legend(axes[1], loc="upper right")
    fig.tight_layout()
    fig.text(0.5, -0.04, "Dotted line: no data collected in between", ha="center", fontsize=8.5, color=TEXT2)
    _save(fig, out, "vw_s4_city_timeline")


def chart_empty_full_latest(k, out):
    fig, axes = plt.subplots(1, 2, figsize=(9.5, 2.8), sharey=True)
    for ax, col, cnt, title in ((axes[0], "empty_pct", "empty_stations", "Empty stations now"),
                                (axes[1], "full_pct", "full_stations", "Full stations now")):
        y = range(len(k))
        ax.barh(list(y), k[col], color=[m.CITY_COLORS[c] for c in k.city], height=0.55)
        for i, row in k.reset_index(drop=True).iterrows():
            ax.text(row[col] + 0.15, i, f"{row[col]:.1f}%  ({int(row[cnt])} stations)", va="center",
                    fontsize=9, color=TEXT)
        ax.set_yticks(list(y), k.city)
        ax.invert_yaxis()
        ax.set_xlim(0, 11)
        ax.set_title(title, fontsize=11)
        ax.set_xlabel("% of stations in service")
        ax.grid(axis="y", visible=False)
    fig.tight_layout()
    _save(fig, out, "vw_s4_city_kpis")


def chart_fill_distribution(st, out):
    fig, axes = plt.subplots(1, 3, figsize=(10, 3.2), sharey=False)
    for ax, city in zip(axes, m.CITIES):
        d = st[(st.city == city) & (st.in_service == 1)].fill_ratio.dropna() * 100
        ax.hist(d, bins=range(0, 105, 5), color=m.CITY_COLORS[city], edgecolor="white", linewidth=1)
        ax.set_title(f"{city}  (n = {len(d):,})", fontsize=11)
        ax.set_xlabel("Station fill rate (%)")
        ax.set_xlim(0, 100)
        ax.grid(axis="x", visible=False)
    axes[0].set_ylabel("Number of stations")
    fig.tight_layout()
    _save(fig, out, "vw_s4_station_latest (newest snapshot)")


def chart_station_maps(st, out):
    import numpy as np
    fig, axes = plt.subplots(1, 3, figsize=(11, 4.4))
    sc = None
    for ax, city in zip(axes, m.CITIES):
        d = st[(st.city == city) & (st.in_service == 1)].dropna(subset=["latitude", "longitude"])
        ok = d[d.fill_ratio.notna()].sort_values("fill_ratio")
        sc = ax.scatter(ok.longitude, ok.latitude, c=ok.fill_ratio * 100, cmap=BLUE_RAMP, vmin=0, vmax=100,
                        s=9, linewidths=0.3, edgecolors="white")
        empty = d[d.is_empty == 1]
        ax.scatter(empty.longitude, empty.latitude, s=14, facecolors="none", edgecolors="#dc3c3d",
                   linewidths=0.9, label="empty")
        ax.set_aspect(1 / np.cos(np.radians(d.latitude.mean())))
        ax.set_title(city, fontsize=11)
        ax.set_anchor("N")
        ax.set_xticks([]); ax.set_yticks([]); ax.grid(False)
        for s in ax.spines.values():
            s.set_visible(False)
    axes[0].legend(loc="lower left", fontsize=8, handletextpad=0.2)
    cb = fig.colorbar(sc, ax=axes, orientation="horizontal", fraction=0.05, pad=0.04, aspect=50)
    cb.set_label("Station fill rate (%) - red ring = empty station", color=TEXT2)
    cb.outline.set_visible(False)
    fig.suptitle("Where the bikes are (newest snapshot)", x=0.01, ha="left", fontweight="bold", fontsize=12)
    _save(fig, out, "vw_s4_station_latest")


def table_html(df, columns, headers, fmt=None):
    fmt = fmt or {}
    head = "".join(f"<th>{html.escape(h)}</th>" for h in headers)
    rows = []
    for _, r in df.iterrows():
        cells = []
        for c in columns:
            v = r[c]
            text = "-" if v is None or (isinstance(v, float) and v != v) else (fmt[c](v) if c in fmt else str(v))
            cls = ' class="num"' if isinstance(v, (int, float)) else ""
            cells.append(f"<td{cls}>{html.escape(text)}</td>")
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>"


def build(db: Path, out_dir: Path) -> dict:
    charts, mdir = out_dir / "charts", out_dir / "metrics"
    charts.mkdir(parents=True, exist_ok=True)
    mdir.mkdir(parents=True, exist_ok=True)

    k, tl, st = m.city_kpis(db), m.city_timeline(db), m.station_latest(db)
    q, fr = m.quality_rates(db), m.freshness(db)
    pe, pf = m.problem_stations(db, "empty"), m.problem_stations(db, "full")
    cc = m.capacity_conflicts(db)

    tables = {"city_kpis": k, "city_timeline": tl, "quality_rates": q, "data_freshness": fr,
              "top_empty_stations": pe, "top_full_stations": pf, "capacity_conflicts": cc}
    for name, df in tables.items():
        df.to_csv(mdir / f"{name}.csv", index=False, encoding="utf-8")

    chart_files = {
        "fill_rate_timeline.png": (chart_fill_timeline, tl),
        "empty_full_timeline.png": (chart_empty_full_timeline, tl),
        "empty_full_now.png": (chart_empty_full_latest, k),
        "fill_rate_distribution.png": (chart_fill_distribution, st),
        "station_maps.png": (chart_station_maps, st),
    }
    for fname, (fn, data) in chart_files.items():
        fn(data, charts / fname)

    def img(name, alt):
        b64 = base64.b64encode((charts / name).read_bytes()).decode()
        return f'<img src="data:image/png;base64,{b64}" alt="{html.escape(alt)}">'

    pct = lambda v: f"{v:.1f}%"
    num = lambda v: f"{int(v):,}"
    built = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    runs = m.pipeline_runs()
    last_run = runs["job_run"].iloc[0].to_dict() if len(runs["job_run"]) else {}

    kpi_cards = "".join(
        f'<div class="card"><div class="dot" style="background:{m.CITY_COLORS[r.city]}"></div>'
        f'<h3>{r.city}</h3><p class="big">{int(r.bikes_available):,}</p><p>bikes available</p>'
        f'<p>{int(r.stations_in_service):,} stations in service &middot; fill rate {r.fill_pct:.1f}%</p>'
        f'<p>empty {r.empty_pct:.1f}% &middot; full {r.full_pct:.1f}%</p></div>'
        for r in k.itertuples())

    findings = [
        f"New York is the fullest system: {k.set_index('city').fill_pct['New York']:.1f}% of usable places hold a bike, "
        f"against {k.set_index('city').fill_pct['Paris']:.1f}% in Paris and {k.set_index('city').fill_pct['Barcelona']:.1f}% in Barcelona.",
        f"Barcelona has the highest share of empty stations ({k.set_index('city').empty_pct['Barcelona']:.1f}% now). "
        f"During the day its fill rate fell from {tl[tl.city=='Barcelona'].fill_pct.iloc[0]:.1f}% to "
        f"{tl[tl.city=='Barcelona'].fill_pct.iloc[-1]:.1f}% (docked bikes {int(tl[tl.city=='Barcelona'].bikes_available.iloc[0]):,} -> "
        f"{int(tl[tl.city=='Barcelona'].bikes_available.iloc[-1]):,}), which suggests more bikes were in use later in the day.",
        f"New York has the most full stations ({k.set_index('city').full_pct['New York']:.1f}% now, "
        f"{int(k.set_index('city').full_stations['New York'])} stations): riders there may not find a place to return a bike.",
        f"Some stations were empty in every snapshot: {int((m.query('SELECT COUNT(*) n FROM vw_s4_station_problem_frequency WHERE empty_share_pct = 100', db).n[0]))} "
        "stations in total. These are the first candidates for rebalancing (moving bikes by truck).",
        "Paris and New York both report readings above capacity (Section 6 of the report). "
        "These rows are kept and flagged, and the dashboard shows them separately.",
    ]

    doc = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Bike Sharing Analytics</title>
<style>
:root{{--text:#191919;--text2:#666;--line:#e6e6e6;--accent:#0E6B6B;--bg:#fff;--soft:#f6f8f8}}
body{{font-family:Segoe UI,Calibri,Helvetica,Arial,sans-serif;color:var(--text);background:var(--bg);margin:0}}
main{{max-width:1040px;margin:0 auto;padding:24px 16px 48px}}
h1{{color:var(--accent);margin:0 0 4px}} h2{{color:var(--accent);margin-top:36px;border-bottom:2px solid var(--line);padding-bottom:4px}}
.meta{{color:var(--text2);font-size:14px}} img{{max-width:100%;height:auto;margin:8px 0}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin:16px 0}}
.card{{background:var(--soft);border-radius:8px;padding:12px 14px;position:relative}} .card h3{{margin:0 0 4px 18px;font-size:15px}}
.card p{{margin:2px 0;font-size:13px;color:var(--text2)}} .card .big{{font-size:28px;font-weight:700;color:var(--text)}}
.dot{{width:12px;height:12px;border-radius:50%;position:absolute;left:12px;top:16px}}
table{{border-collapse:collapse;width:100%;font-size:13px;margin:8px 0 16px}} th{{background:var(--accent);color:#fff;text-align:left;padding:6px}}
td{{border-bottom:1px solid var(--line);padding:5px 6px}} td.num{{text-align:right;font-variant-numeric:tabular-nums}}
li{{margin:4px 0}} .note{{background:#fff8e6;border-left:4px solid #A88A45;padding:8px 12px;font-size:14px}}
</style></head><body><main>
<h1>Bike Sharing Analytics - New York, Paris, Barcelona</h1>
<p class="meta">Data: GBFS feeds collected 29 Nov 2026 ({', '.join(f'{r.city}: {int(r.snapshots)} snapshots' for r in fr.itertuples())}).
Report built {built} from <code>{html.escape(db.name)}</code>. Last pipeline run: {html.escape(str(last_run.get('status', 'not recorded')))}
{html.escape(str(last_run.get('finished_at', '')))}.</p>
<div class="cards">{kpi_cards}</div>

<h2>1. Main findings</h2><ol>{''.join(f'<li>{html.escape(f)}</li>' for f in findings)}</ol>

<h2>2. City overview (newest snapshot)</h2>
{table_html(k, ['city','snapshot_utc','stations','stations_in_service','total_capacity','bikes_available','docks_available','fill_pct','empty_stations','empty_pct','full_stations','full_pct'],
            ['City','Snapshot (UTC)','Stations','In service','Capacity','Bikes','Free docks','Fill %','Empty','Empty %','Full','Full %'],
            {'stations':num,'stations_in_service':num,'total_capacity':num,'bikes_available':num,'docks_available':num,'fill_pct':pct,'empty_stations':num,'empty_pct':pct,'full_stations':num,'full_pct':pct})}
{img('empty_full_now.png', 'Bar charts of the share of empty and full stations per city')}

<h2>3. Change during the day</h2>
{img('fill_rate_timeline.png', 'Line chart of the fill rate of each city over collection time')}
{img('empty_full_timeline.png', 'Line charts of the share of empty and full stations over time')}
{table_html(tl.assign(collected_at=tl.collected_at.dt.strftime('%H:%M')), ['city','collected_at','bikes_available','docks_available','fill_pct','empty_pct','full_pct'],
            ['City','Time (UTC)','Bikes','Free docks','Fill %','Empty %','Full %'],
            {'bikes_available':num,'docks_available':num,'fill_pct':pct,'empty_pct':pct,'full_pct':pct})}

<h2>4. Stations</h2>
{img('station_maps.png', 'Maps of stations coloured by fill rate; empty stations circled')}
{img('fill_rate_distribution.png', 'Histograms of station fill rate per city')}
<h3>Stations most often empty (top 10 per city)</h3>
{table_html(pe, ['city','name','capacity','times','snapshots_in_service','share_pct'], ['City','Station','Capacity','Times empty','Snapshots','Empty share'], {'share_pct':pct})}
<h3>Stations most often full (top 10 per city)</h3>
{table_html(pf, ['city','name','capacity','times','snapshots_in_service','share_pct'], ['City','Station','Capacity','Times full','Snapshots','Full share'], {'share_pct':pct})}

<h2>5. Data quality and freshness</h2>
{table_html(q, ['city','status_rows','capacity_exceeded_rows','last_reported_86400_rows','not_installed_rows','stale_status_feed_pct','feed_time_ahead_pct'],
            ['City','Status rows','Above capacity','last_reported 86400','Not installed','Stale feed %','Feed time ahead %'],
            {'status_rows':num,'stale_status_feed_pct':pct,'feed_time_ahead_pct':pct})}
{table_html(fr, ['city','first_collection_utc','newest_collection_utc','snapshots','status_ttl_seconds','status_feed_age_seconds'],
            ['City','First collection (UTC)','Newest collection (UTC)','Snapshots','Status TTL (s)','Feed age at download (s)'])}

<h2>6. Metric definitions</h2>
<table><thead><tr><th>Metric</th><th>SQL source</th><th>Formula</th><th>Meaning</th></tr></thead><tbody>
{''.join(f'<tr><td>{html.escape(a)}</td><td><code>{html.escape(b)}</code></td><td>{html.escape(c)}</td><td>{html.escape(d)}</td></tr>' for a,b,c,d in m.METRICS)}
</tbody></table>
<div class="note"><b>Limits of this analysis</b><ul>{''.join(f'<li>{html.escape(x)}</li>' for x in m.LIMITS)}</ul></div>
</main></body></html>"""
    (out_dir / "analytics_report.html").write_text(doc, encoding="utf-8")

    manifest = {
        "built_at_utc": built, "database": str(db.name),
        "views_used": ["vw_s4_city_kpis", "vw_s4_city_timeline", "vw_s4_station_latest",
                       "vw_s4_station_problem_frequency", "vw_s4_quality_rates", "vw_s4_data_freshness",
                       "vw_capacity_conflicts"],
        "charts": sorted(chart_files), "metric_tables": {n: int(len(d)) for n, d in tables.items()},
        "findings": findings,
    }
    (out_dir / "serving_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main():
    ap = argparse.ArgumentParser(description="Build Stage 4 charts, metric tables and the HTML report")
    ap.add_argument("--db", type=Path, default=m.DEFAULT_DB)
    ap.add_argument("--out", type=Path, default=m.ROOT / "stage4_output")
    args = ap.parse_args()
    manifest = build(args.db, args.out)
    print(json.dumps({k: manifest[k] for k in ("charts", "metric_tables")}, indent=2))
    print("Report:", args.out / "analytics_report.html")


if __name__ == "__main__":
    main()
