"""Cross-check the three chart encodings against independent SQLite queries."""
import sqlite3
import unittest

from app import BANDS, DB_PATH, dashboard_view


class DashboardChecks(unittest.TestCase):
    def test_views_match_filtered_sql(self):
        with sqlite3.connect(DB_PATH) as db:
            for minimum, allowed in [(4, BANDS), (5.5, ["Intermediate", "Deep"]), (6, ["Shallow"])]:
                with self.subTest(minimum=minimum, bands=allowed):
                    marks = ",".join("?" for _ in allowed)
                    rows = db.execute(
                        f"""SELECT date_utc, depth_band, count(*), max(magnitude)
                            FROM earthquakes WHERE magnitude >= ? AND depth_band IN ({marks})
                            GROUP BY date_utc, depth_band""",
                        [minimum, *allowed],
                    ).fetchall()
                    count, maximum, _, daily, bands, scatter = dashboard_view(minimum, allowed)
                    total = sum(row[2] for row in rows)
                    self.assertEqual(count, f"{total:,}")
                    self.assertEqual(maximum, f"{max(row[3] for row in rows):.1f}")
                    self.assertEqual(len(daily.data[0].y), 30)
                    self.assertEqual(sum(daily.data[0].y), total)
                    plotted_counts = {trace.name: trace.x[0] for trace in bands.data}
                    for band in BANDS:
                        self.assertEqual(plotted_counts[band], sum(row[2] for row in rows if row[1] == band))
                    self.assertEqual(sum(len(trace.x) for trace in scatter.data), total)

    def test_empty_filters(self):
        for minimum, bands in [(4, []), (4, None), (9, BANDS)]:
            with self.subTest(minimum=minimum, bands=bands):
                count, maximum, median, *figs = dashboard_view(minimum, bands)
                self.assertEqual((count, maximum, median), ("0", "—", "—"))
                for fig in figs:
                    self.assertFalse(fig.data)
                    self.assertIn("No matching events", fig.layout.annotations[0].text)


if __name__ == "__main__":
    unittest.main()
