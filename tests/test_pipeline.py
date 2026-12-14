"""Check data-quality decisions that are hard to spot in the presentation data."""
from copy import deepcopy
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import requests

from data_pipeline import DATA_DIR, clean_payload, fetch_geojson, run_pipeline


class PipelineTests(unittest.TestCase):
    def test_duplicate_revisions_optional_fields_and_boundary_filters(self):
        template = json.loads((DATA_DIR / "usgs_raw.geojson").read_bytes())["features"][0]

        def example(event_id, depth, **properties):
            feature = deepcopy(template)
            feature["id"] = event_id
            feature["geometry"]["coordinates"][2] = depth
            feature["properties"].update(properties)
            return feature

        records = [
            example("revised", 12, updated=1),
            example("revised", 70, updated=2, place="  North   Pacific  ", felt=None),
            example("deep", 300, place=None, felt=0),
            example("above_reference", -1),
            example("small", 25, mag=3.9),
            example("other_event", 25, type="explosion"),
            example("at_window_end", 25, time=1796860800000),  # Dec 10, midnight UTC
            example("bad_geom", None),
            example("  ", 25),
        ]
        df, audit = clean_payload({"type": "FeatureCollection", "features": records})
        events = df.set_index("event_id")
        self.assertEqual(audit["raw_features"], 9)
        self.assertEqual(audit["missing_id_removed"], 1)
        self.assertEqual(audit["invalid_essential_or_geometry_removed"], 1)
        self.assertEqual(audit["duplicate_ids_removed"], 1)
        self.assertEqual(audit["out_of_scope_removed"], 3)
        self.assertEqual(events.at["revised", "depth_band"], "Intermediate")
        self.assertEqual(events.at["deep", "depth_band"], "Deep")
        self.assertEqual(events.at["above_reference", "depth_band"], "Shallow")
        self.assertEqual(events.at["revised", "place"], "North Pacific")
        self.assertEqual(events.at["deep", "place"], "Location not reported")
        self.assertTrue(events.loc[["revised"], "felt_reports"].isna().all())
        self.assertEqual(events.at["deep", "felt_reports"], 0)

    def test_live_http_error_is_reported(self):
        with patch("data_pipeline.requests.get") as get:
            get.return_value.raise_for_status.side_effect = requests.HTTPError("503 unavailable")
            with self.assertRaisesRegex(RuntimeError, "503"):
                fetch_geojson()

    def test_malformed_refresh_leaves_saved_database_usable(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp)
            raw = (DATA_DIR / "usgs_raw.geojson").read_bytes()
            (target / "usgs_raw.geojson").write_bytes(raw)
            audit = run_pipeline(offline=True, data_dir=target)
            with patch("data_pipeline.fetch_geojson", return_value=b'{"bad":"payload"}'):
                with self.assertRaises(ValueError):
                    run_pipeline(data_dir=target)
            with closing(sqlite3.connect(target / "earthquakes.db")) as conn:
                saved = conn.execute("SELECT COUNT(*), COUNT(DISTINCT event_id) FROM earthquakes").fetchone()
                self.assertEqual(saved, (audit["clean_events"], audit["clean_events"]))
            self.assertEqual((target / "usgs_raw.geojson").read_bytes(), raw)


if __name__ == "__main__":
    unittest.main()
