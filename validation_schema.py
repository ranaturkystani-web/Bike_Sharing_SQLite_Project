"""Pandera schemas (data contracts) for the Stage 2 cleaned outputs.

Pandera is REQUIRED. If it is not installed the pipeline stops with an error;
there is no silent fallback to manual checks. Any row that breaks a rule raises
pandera.errors.SchemaErrors, which stops the run before bad data reaches SQLite.
"""
from __future__ import annotations

import pandas as pd

try:
    import pandera.pandas as pa
except ImportError:  # older Pandera versions
    try:
        import pandera as pa
    except ImportError as error:
        raise RuntimeError(
            "Pandera is required for data validation. Install it with: pip install -r requirements.txt"
        ) from error

def _pandera_version():
    from importlib.metadata import version
    return version("pandera")


FLAG = pa.Column("Int64", nullable=True, checks=pa.Check.isin([0, 1]))
COUNT = pa.Column("Int64", nullable=True, checks=pa.Check.ge(0))


def capacity_flag_is_correct(df: pd.DataFrame) -> pd.Series:
    """Every row where bikes + docks > capacity must carry capacity_exceeded = True.

    The cleaning step flags these rows instead of deleting them. This check makes
    sure no such row can reach the database without its flag.
    """
    total = df["bikes_available"].astype("Float64") + df["docks_available"].astype("Float64")
    over = (total > df["station_capacity"].astype("Float64")).fillna(False)
    flagged = df["capacity_exceeded"].astype("boolean").fillna(False)
    return ~over | flagged


def placeholder_flag_is_correct(df: pd.DataFrame) -> pd.Series:
    """last_reported = 86400 must never be stored as a real date."""
    return ~(df["last_reported_placeholder_86400"].astype(bool) & df["last_reported"].notna())


STATION_SCHEMA = pa.DataFrameSchema(
    {
        "city": pa.Column(str, nullable=False, checks=pa.Check.isin(["New York", "Paris", "Barcelona"])),
        "station_id": pa.Column(str, nullable=False, checks=pa.Check.str_length(min_value=1)),
        "latitude": pa.Column(float, nullable=True, checks=pa.Check.in_range(-90, 90)),
        "longitude": pa.Column(float, nullable=True, checks=pa.Check.in_range(-180, 180)),
        "capacity": COUNT,
    },
    strict=False, coerce=True, unique=["city", "station_id"], name="stations_clean",
)

HISTORY_SCHEMA = pa.DataFrameSchema(
    {
        "city": pa.Column(str, nullable=False),
        "station_id": pa.Column(str, nullable=False),
        "collected_at": pa.Column(str, nullable=False),
        "bikes_available": COUNT,
        "docks_available": COUNT,
        "bikes_disabled": COUNT,
        "docks_disabled": COUNT,
        "is_installed": FLAG,
        "is_renting": FLAG,
        "is_returning": FLAG,
        "station_capacity": COUNT,
        "capacity_exceeded": pa.Column("boolean", nullable=True),
        "last_reported_placeholder_86400": pa.Column(bool, nullable=False),
        "info_ttl_seconds": COUNT,
        "status_ttl_seconds": COUNT,
    },
    checks=[
        pa.Check(capacity_flag_is_correct, error="bikes + docks > capacity without capacity_exceeded flag"),
        pa.Check(placeholder_flag_is_correct, error="last_reported 86400 stored as a real timestamp"),
    ],
    strict=False, coerce=True, unique=["city", "station_id", "collected_at"], name="station_status_history",
)

FRESHNESS_SCHEMA = pa.DataFrameSchema(
    {
        "city": pa.Column(str, nullable=False),
        "collected_at": pa.Column(str, nullable=False),
        "info_ttl_seconds": COUNT,
        "status_ttl_seconds": COUNT,
    },
    strict=False, coerce=True, unique=["city", "collected_at"], name="feed_freshness_history",
)

VEHICLE_SCHEMA = pa.DataFrameSchema(
    {
        "city": pa.Column(str, nullable=False),
        "collected_at": pa.Column(str, nullable=False),
        "feed_name": pa.Column(str, nullable=False),
        "vehicle_type_id": pa.Column(str, nullable=False),
        "available_vehicle_count": pa.Column("Int64", nullable=False, checks=pa.Check.ge(0)),
        "total_vehicle_records_observed": pa.Column("Int64", nullable=False, checks=pa.Check.ge(0)),
    },
    # Privacy rule: rotating vehicle identifiers must never be output.
    checks=pa.Check(lambda df: not ({"bike_id", "vehicle_id"} & {c.casefold() for c in df.columns}),
                    element_wise=False, error="vehicle identifier column present"),
    strict=False, coerce=True,
    unique=["city", "collected_at", "feed_name", "vehicle_type_id"], name="free_vehicle_type_counts",
)


def validate_with_pandera(stations, history, freshness, vehicle_counts) -> dict:
    """Validate all outputs. lazy=True collects every failure before raising."""
    STATION_SCHEMA.validate(stations, lazy=True)
    HISTORY_SCHEMA.validate(history, lazy=True)
    if len(freshness):
        FRESHNESS_SCHEMA.validate(freshness, lazy=True)
    if len(vehicle_counts):
        VEHICLE_SCHEMA.validate(vehicle_counts, lazy=True)
    return {
        "engine": "Pandera",
        "pandera_version": _pandera_version(),
        "status": "passed",
        "schemas": [STATION_SCHEMA.name, HISTORY_SCHEMA.name, FRESHNESS_SCHEMA.name, VEHICLE_SCHEMA.name],
        "stations_rows": int(len(stations)),
        "history_rows": int(len(history)),
        "freshness_rows": int(len(freshness)),
        "free_vehicle_rows": int(len(vehicle_counts)),
    }
