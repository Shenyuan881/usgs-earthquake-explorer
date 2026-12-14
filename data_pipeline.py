"""Collect, validate and store the 30-day USGS earthquake catalog in SQLite."""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
import requests


DATA_DIR = Path(__file__).resolve().parent / "data"
ENDPOINT = "https://earthquake.usgs.gov/fdsnws/event/1/query"
START_UTC = "2026-11-10"
STOP_UTC = "2026-12-10"  # exclusive, midnight UTC
PARAMS = {
    "format": "geojson", "starttime": START_UTC + "T00:00:00",
    "endtime": "2026-12-09T23:59:59.999",  # USGS endtime is inclusive.
    "minmagnitude": 4, "eventtype": "earthquake", "orderby": "time-asc",
    "limit": 20000,
}
FIELDS = [
    "event_id", "time_utc", "date_utc", "place", "magnitude", "depth_km",
    "depth_band", "longitude", "latitude", "mag_type", "updated_utc",
    "event_url", "felt_reports",
]


def fetch_geojson():
    """Fetch the public REST endpoint; keep the exact response bytes for replay."""
    try:
        response = requests.get(ENDPOINT, params=PARAMS, timeout=(10, 45))
        response.raise_for_status()
    except requests.RequestException as exc:
        raise RuntimeError(f"USGS request failed: {exc}") from exc
    if response.status_code != 200:
        raise ValueError(f"Expected a USGS data response (HTTP 200), got {response.status_code}.")
    return response.content


def clean_payload(payload):
    """Flatten one GeoJSON point per event and return clean rows plus an audit."""
    if not isinstance(payload, dict) or payload.get("type") != "FeatureCollection":
        raise ValueError("Expected a USGS GeoJSON FeatureCollection.")
    features = payload.get("features")
    if not isinstance(features, list) or not features:
        raise ValueError("No event list was found. The existing database is preserved.")
    if len(features) >= PARAMS["limit"]:
        raise ValueError("A single page may be incomplete. Split the requested period before processing.")
    if any(not isinstance(f, dict) for f in features):
        raise ValueError("Invalid feature in the USGS event list.")
    meta_count = (payload.get("metadata") or {}).get("count")
    if meta_count is not None and meta_count != len(features):
        raise ValueError("USGS metadata and the number of returned features disagree.")

    flat = pd.json_normalize(features)
    # Explicit reindex also handles an optional field missing from every feature.
    source_fields = {
        "id": "event_id", "properties.time": "time_utc", "properties.updated": "updated_utc",
        "properties.type": "event_type", "properties.mag": "magnitude",
        "properties.place": "place", "properties.magType": "mag_type",
        "properties.url": "event_url", "properties.felt": "felt_reports",
        "geometry.type": "geometry_type", "geometry.coordinates": "coordinates",
    }
    df = flat.reindex(columns=list(source_fields)).rename(columns=source_fields)
    # GeoJSON position is longitude first, then latitude, then depth in km.
    coords = df.pop("coordinates").map(lambda x: x if isinstance(x, list) and len(x) >= 3 else [])
    for i, field in enumerate(["longitude", "latitude", "depth_km"]):
        df[field] = coords.str.get(i)

    for field in ["event_id", "event_type", "geometry_type", "place", "mag_type", "event_url"]:
        df[field] = df[field].astype("string").str.strip().replace("", pd.NA)
    df["place"] = df["place"].str.replace(r"\s+", " ", regex=True)
    df["event_type"] = df["event_type"].str.lower()
    df["mag_type"] = df["mag_type"].str.lower()
    for field in ["magnitude", "longitude", "latitude", "depth_km", "felt_reports"]:
        df[field] = pd.to_numeric(df[field], errors="coerce").replace([np.inf, -np.inf], np.nan)
    for field in ["time_utc", "updated_utc"]:
        df[field] = pd.to_datetime(pd.to_numeric(df[field], errors="coerce"),
                                   unit="ms", utc=True, errors="coerce")

    audit = {"raw_features": len(df)}
    id_ok = df["event_id"].notna()
    audit["missing_id_removed"] = int((~id_ok).sum())
    df = df.loc[id_ok].sort_values("updated_utc", kind="stable", na_position="first")
    repeated = df.duplicated("event_id", keep="last")  # latest known revision wins.
    audit["duplicate_ids_removed"] = int(repeated.sum())
    df = df.loc[~repeated].copy()

    # Missing essentials cannot support comparisons; fabricating a depth or
    # magnitude would distort the very distributions the dashboard displays.
    essential = ["time_utc", "magnitude", "depth_km", "latitude", "longitude"]
    valid = (df[essential].notna().all(axis=1) & df["geometry_type"].eq("Point")
             & df["latitude"].between(-90, 90) & df["longitude"].between(-180, 180)
             & df["depth_km"].between(-100, 1000)).fillna(False)
    audit["invalid_essential_or_geometry_removed"] = int((~valid).sum())
    df = df.loc[valid]
    relevant = (df["event_type"].eq("earthquake") & df["magnitude"].ge(4)
                & df["time_utc"].ge(pd.Timestamp(START_UTC, tz="UTC"))
                & df["time_utc"].lt(pd.Timestamp(STOP_UTC, tz="UTC"))).fillna(False)
    audit["out_of_scope_removed"] = int((~relevant).sum())
    df = df.loc[relevant].copy()
    if df.empty:
        raise ValueError("No usable earthquake records remain after cleaning.")

    audit["missing_place_labelled"] = int(df["place"].isna().sum())
    df["place"] = df["place"].fillna("Location not reported")
    # Missing felt reports mean 'unreported', not zero people feeling an event.
    felt = df["felt_reports"]
    df["felt_reports"] = felt.where(felt.ge(0) & felt.mod(1).eq(0)).astype("Int64")
    audit["unknown_felt_reports_retained"] = int(df["felt_reports"].isna().sum())
    df["depth_band"] = pd.cut(df["depth_km"], [-np.inf, 70, 300, np.inf],
                              labels=["Shallow", "Intermediate", "Deep"], right=False)
    df["date_utc"] = df["time_utc"].dt.strftime("%Y-%m-%d")
    df.sort_values(["time_utc", "event_id"], inplace=True)
    for field in ["time_utc", "updated_utc"]:
        # Fixed-width UTC ISO strings preserve chronology in SQLite TEXT fields.
        df[field] = df[field].dt.strftime("%Y-%m-%dT%H:%M:%S.%f").str.slice(stop=-3) + "Z"
    audit["clean_events"] = len(df)
    audit["depth_counts"] = {str(k): int(v) for k, v in df.groupby("depth_band", observed=True).size().items()}
    return df[FIELDS].reset_index(drop=True), audit


SCHEMA = """
CREATE TABLE earthquakes (
    event_id TEXT NOT NULL PRIMARY KEY,
    time_utc TEXT NOT NULL,
    date_utc TEXT NOT NULL CHECK(date_utc = substr(time_utc, 1, 10)),
    place TEXT NOT NULL,
    magnitude REAL NOT NULL CHECK(magnitude >= 4),
    depth_km REAL NOT NULL CHECK(depth_km BETWEEN -100 AND 1000),
    depth_band TEXT NOT NULL CHECK(depth_band = CASE
        WHEN depth_km < 70 THEN 'Shallow' WHEN depth_km < 300 THEN 'Intermediate' ELSE 'Deep' END),
    longitude REAL NOT NULL CHECK(longitude BETWEEN -180 AND 180),
    latitude REAL NOT NULL CHECK(latitude BETWEEN -90 AND 90),
    mag_type TEXT,
    updated_utc TEXT,
    event_url TEXT,
    felt_reports INTEGER CHECK(felt_reports >= 0)
);
CREATE INDEX earthquakes_day_mag ON earthquakes(date_utc, magnitude);
CREATE INDEX earthquakes_depth_mag ON earthquakes(depth_band, magnitude);
CREATE TABLE provenance (key TEXT NOT NULL PRIMARY KEY, value_json TEXT NOT NULL);
"""


def write_database(path, df, audit):
    """Populate a fresh database and check the entire saved depth distribution."""
    conn = sqlite3.connect(path)
    try:
        conn.executescript(SCHEMA)
        df.to_sql("earthquakes", conn, if_exists="append", index=False)
        conn.executemany("INSERT INTO provenance VALUES (?, ?)",
                         [(k, json.dumps(v)) for k, v in audit.items()])
        conn.commit()
        counts = dict(conn.execute("SELECT depth_band, COUNT(*) FROM earthquakes GROUP BY depth_band"))
        if counts != audit["depth_counts"] or conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Saved SQLite rows failed validation.")
    finally:
        conn.close()


def run_pipeline(offline=False, data_dir=None):
    """Refresh data/live by default, or reproduce the frozen data/ snapshot offline."""
    target = Path(data_dir) if data_dir is not None else DATA_DIR if offline else DATA_DIR / "live"
    target.mkdir(parents=True, exist_ok=True)
    if not offline and target.resolve() == DATA_DIR.resolve():
        raise ValueError("Choose data/live or another directory to preserve the frozen presentation snapshot.")
    raw_path = target / "usgs_raw.geojson"
    raw = raw_path.read_bytes() if offline else fetch_geojson()
    payload = json.loads(raw)
    df, audit = clean_payload(payload)
    metadata = payload.get("metadata") or {}
    audit["source_api"] = ENDPOINT
    audit["query_url"] = metadata.get("url")
    audit["query_parameters"] = PARAMS.copy()
    generated = pd.to_datetime(metadata.get("generated"), unit="ms", utc=True)
    audit["api_generated_utc"] = generated.isoformat() if pd.notna(generated) else None
    audit["sha256_raw"] = hashlib.sha256(raw).hexdigest()
    # Stage on the same filesystem; a failed request or invalid payload never
    # replaces a working database. The database has its own copy of provenance.
    with TemporaryDirectory(dir=target) as temporary:
        stage = Path(temporary)
        write_database(stage / "earthquakes.db", df, audit)
        (stage / "audit.json").write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")
        if not offline:
            (stage / raw_path.name).write_bytes(raw)
            (stage / raw_path.name).replace(raw_path)
        (stage / "audit.json").replace(target / "audit.json")
        (stage / "earthquakes.db").replace(target / "earthquakes.db")
    return audit


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--offline", action="store_true", help="rebuild from saved GeoJSON")
    mode.add_argument("--live", action="store_true", help="request the latest catalog revision (default)")
    parser.add_argument("--data-dir", type=Path, help="override data/ (offline) or data/live/ (live)")
    args = parser.parse_args()
    try:
        print(json.dumps(run_pipeline(args.offline, args.data_dir), indent=2))
    except (RuntimeError, OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"Pipeline stopped: {exc}\n")
