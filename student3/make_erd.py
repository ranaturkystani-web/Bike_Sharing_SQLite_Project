"""
Student 3 - ER diagram generator.
Builds the ER diagram of the bike_sharing SQLite schema with Graphviz.

Output: student3/erd.dot (source), student3/erd.png and student3/erd.svg
Requires Graphviz (the `dot` command). Usage: python student3/make_erd.py
"""
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent

# (column, type, key) - key: "PK", "FK", "PK, FK" or ""
TABLES = {
    "cities": ("3 rows", [("city", "TEXT", "PK")], 0),
    "stations": ("4,579 rows", [
        ("city", "TEXT", "PK, FK"), ("station_id", "TEXT", "PK"),
        ("name", "TEXT", ""), ("latitude", "REAL", ""), ("longitude", "REAL", ""),
        ("capacity", "INTEGER", ""), ("invalid_coordinates", "INTEGER", ""),
        ("metadata_collected_at", "TEXT", ""),
        ("observed_in_current_snapshot", "INTEGER", ""),
    ], 7),
    "station_status_history": ("39,600 rows", [
        ("city", "TEXT", "PK, FK"), ("station_id", "TEXT", "PK, FK"),
        ("collected_at", "TEXT", "PK"),
        ("bikes_available", "INTEGER", ""), ("docks_available", "INTEGER", ""),
        ("last_reported", "TEXT", ""), ("status_ttl_seconds", "INTEGER", ""),
        ("status_missing", "INTEGER", ""), ("is_installed", "INTEGER", ""),
        ("station_capacity", "INTEGER", ""), ("capacity_exceeded", "INTEGER", ""),
        ("last_reported_placeholder_86400", "INTEGER", ""), ("issue_flags", "TEXT", ""),
        ("source_file", "TEXT", ""),
    ], 26),
    "feed_freshness_history": ("24 rows", [
        ("city", "TEXT", "PK, FK"), ("collected_at", "TEXT", "PK"),
        ("info_last_updated", "TEXT", ""), ("info_ttl_seconds", "INTEGER", ""),
        ("status_last_updated", "TEXT", ""), ("status_ttl_seconds", "INTEGER", ""),
        ("info_feed_stale_by_ttl", "INTEGER", ""), ("status_feed_stale_by_ttl", "INTEGER", ""),
    ], 12),
    "free_vehicle_type_counts": ("6 rows", [
        ("city", "TEXT", "PK, FK"), ("collected_at", "TEXT", "PK"),
        ("feed_name", "TEXT", "PK"), ("vehicle_type_id", "TEXT", "PK"),
        ("available_vehicle_count", "INTEGER", ""),
        ("total_vehicle_records_observed", "INTEGER", ""), ("ttl_seconds", "INTEGER", ""),
    ], 4),
    "raw_gbfs_feed_stage": ("28 rows", [
        ("city", "TEXT", "PK, FK"), ("collected_at", "TEXT", "PK"),
        ("feed_name", "TEXT", "PK"), ("payload", "TEXT/JSON", ""), ("source_file", "TEXT", ""),
    ], 0),
}

CORE = {"cities", "stations", "station_status_history"}
HEAD_CORE, HEAD_AUDIT = "#1F4E79", "#5B6770"
KEY_BG = {"PK": "#FCE9B8", "PK, FK": "#FCE9B8", "FK": "#DDEBF7", "": "#FFFFFF"}


def label(name: str) -> str:
    rows_txt, cols, more = TABLES[name]
    head = HEAD_CORE if name in CORE else HEAD_AUDIT
    out = ['<<TABLE BORDER="1" CELLBORDER="0" CELLSPACING="0" CELLPADDING="5" COLOR="#8A8A8A">',
           f'<TR><TD COLSPAN="3" BGCOLOR="{head}"><FONT COLOR="white"><B>{name}</B></FONT>'
           f'<FONT COLOR="#D9E2EC" POINT-SIZE="10">  ({rows_txt})</FONT></TD></TR>']
    for col, typ, key in cols:
        bg = KEY_BG[key]
        c = f"<B>{col}</B>" if "PK" in key else col
        out.append(f'<TR><TD ALIGN="LEFT" BGCOLOR="{bg}"><FONT POINT-SIZE="9" COLOR="#7A5C00">'
                   f'{key or " "}</FONT></TD><TD ALIGN="LEFT" BGCOLOR="{bg}">{c}</TD>'
                   f'<TD ALIGN="LEFT" BGCOLOR="{bg}"><FONT COLOR="#666666" POINT-SIZE="10">'
                   f'{typ}</FONT></TD></TR>')
    if more:
        out.append(f'<TR><TD COLSPAN="3" ALIGN="LEFT"><FONT COLOR="#777777" POINT-SIZE="9">'
                   f'<I>+ {more} more columns (freshness, provenance, status flags)</I></FONT></TD></TR>')
    out.append("</TABLE>>")
    return "".join(out)


EDGES = [  # parent, child, label
    ("cities", "stations", "contains\n1 : N"),
    ("stations", "station_status_history", "has observations\n1 : N"),
    ("cities", "feed_freshness_history", "monitors\n1 : N"),
    ("cities", "free_vehicle_type_counts", "aggregates\n1 : N"),
    ("cities", "raw_gbfs_feed_stage", "stages raw JSON\n1 : N"),
]


def build_dot() -> str:
    lines = [
        "digraph ERD {",
        '  graph [rankdir=LR, splines=spline, nodesep=0.6, ranksep=1.4, pad=0.3, '
        'fontname="Helvetica", labelloc=t, fontsize=18, '
        'label="Bike Sharing Data Engineering Project - Storage Layer ER Diagram (SQLite 3)\\n'
        'Core model: cities -> stations -> station_status_history   |   '
        'grey tables = audit / staging"];',
        '  node [shape=plaintext, fontname="Helvetica", fontsize=11];',
        '  edge [fontname="Helvetica", fontsize=9, color="#4A4A4A", dir=both, '
        'arrowtail=teetee, arrowhead=crowodot];',
    ]
    for name in TABLES:
        lines.append(f"  {name} [label={label(name)}];")
    lines.append("  { rank=same; stations; feed_freshness_history; free_vehicle_type_counts; "
                 "raw_gbfs_feed_stage; }")
    for parent, child, text in EDGES:
        lines.append(f'  {parent} -> {child} [label="{text}"];')
    lines.append(
        '  legend [label=<<TABLE BORDER="0" CELLBORDER="1" CELLSPACING="0" CELLPADDING="4">'
        '<TR><TD COLSPAN="2"><B>Legend</B></TD></TR>'
        '<TR><TD BGCOLOR="#FCE9B8">PK</TD><TD ALIGN="LEFT">part of primary key</TD></TR>'
        '<TR><TD BGCOLOR="#FCE9B8">PK, FK</TD><TD ALIGN="LEFT">key column that references a parent</TD></TR>'
        '<TR><TD>|| ---- o&lt;</TD><TD ALIGN="LEFT">one parent : zero or many children</TD></TR>'
        '</TABLE>>];')
    lines.append("  station_status_history -> legend [style=invis, dir=none];")
    lines.append("}")
    return "\n".join(lines)


def main() -> None:
    dot_src = build_dot()
    (HERE / "erd.dot").write_text(dot_src, encoding="utf-8")
    exe = shutil.which("dot")
    if not exe:
        print("Graphviz 'dot' not found; wrote erd.dot only.")
        return
    for fmt, extra in (("png", ["-Gdpi=170"]), ("svg", [])):
        subprocess.run([exe, f"-T{fmt}", *extra, "-o", str(HERE / f"erd.{fmt}"),
                        str(HERE / "erd.dot")], check=True)
    print("Wrote erd.dot, erd.png, erd.svg in", HERE)


if __name__ == "__main__":
    main()
