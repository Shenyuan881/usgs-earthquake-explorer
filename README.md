# A month of earthquakes

An interactive exploration of earthquakes of magnitude 4.0 and above in the USGS global catalog, November 10 through December 9, 2026 (UTC).

**Team** · Shenyuan Li, Tingxuan Nan, Bonian Jin

[Open in Colab](https://colab.research.google.com/github/Shenyuan881/usgs-earthquake-explorer/blob/main/Earthquake_Explorer.ipynb) · [Download the digital poster](presentation/Digital_Poster.pdf)

This project gives students and science communicators a way to check claims about an earthquake catalog using the underlying events. Which days had unusually many recorded events within this window? What share fell in each depth band? How does the picture change when we raise the magnitude threshold?

One record represents one catalog event. Counts refer to this date window and magnitude threshold. They do not measure damage or predict the next earthquake.

![The running dashboard with its magnitude slider, depth checklist, summary values and three linked charts](docs/dashboard.png)

## What the catalog shows

| Question | Observation from the frozen presentation sample |
|---|---|
| When was activity highest? | November 30 had 100 of the 968 recorded events. The median day had 29. |
| What depths were common? | 686 events (70.9%) were shallower than 70 km, 212 were between 70 and less than 300 km, and 70 were at least 300 km deep. |
| Which events remain at M6.0 and above? | 12 remained. Two of the 12 were deep. The largest event in the whole sample was M7.4 at 10 km depth, 295 km ESE of Attu Station, Alaska. |

The catalog includes different magnitude measurement methods. Overlapping points on the scatter plot may represent several events. A same-day peak and a large event cannot establish an aftershock relationship without additional spatial and temporal analysis.

## Run in Colab

Open [the public notebook](https://colab.research.google.com/github/Shenyuan881/usgs-earthquake-explorer/blob/main/Earthquake_Explorer.ipynb) and choose **Runtime → Run all**. The poster's Colab QR code opens the class copy for users signed in with their TC account. Anyone can use the public notebook linked here.

The notebook includes the original snapshot, its fingerprint, the Python modules and the stylesheet. It builds SQLite in a fresh working directory, queries the saved rows and displays the dashboard inside the final code cell. No source files or data need a separate upload.

## Run locally

With Python 3.11 or newer, open a terminal in the project root. Creating a virtual environment first is optional.

```sh
python -m pip install -r requirements.txt
python data_pipeline.py --offline
python app.py
```

Open **http://127.0.0.1:8050** and use Ctrl+C in the terminal to stop. The included database also allows the app to start immediately after installation.

To reproduce the API collection against the current USGS catalog, run `python data_pipeline.py --live`. The default live destination is `data/live/`, with its own raw response, audit and database. This keeps the archive used for the talk reproducible. To check the pipeline's edge cases, run `python -m unittest discover -s tests -v`.

## Data flow

1. **USGS REST → GeoJSON.** Python requests the global recorded earthquakes using `GET https://earthquake.usgs.gov/fdsnws/event/1/query`. Parameters include `format=geojson`, `eventtype=earthquake`, `minmagnitude=4`, `starttime=2026-11-10T00:00:00` and `endtime=2026-12-09T23:59:59.999`. The API is public and needs no key. The collector checks for timeouts, HTTP failures, invalid payloads and results that may have reached the single-page limit. [API reference](https://earthquake.usgs.gov/fdsnws/event/1/)
2. **GeoJSON → Pandas.** One feature supplies one event ID, nested properties and a longitude/latitude/depth tuple. The pipeline standardizes strings, interprets epoch times in UTC, keeps the latest revision for duplicate IDs, validates geometry and required numbers, and removes out-of-scope rows. A vectorized depth classification creates the three bands used in the charts. Unreported felt counts stay NULL (853 events in this snapshot). [GeoJSON field guide](https://earthquake.usgs.gov/earthquakes/feed/v1.0/geojson.php) · [USGS depth zones](https://www.usgs.gov/programs/earthquake-hazards/determining-depth-earthquake)
3. **Pandas → SQLite.** The `earthquakes` table has one row per primary key `event_id`, numeric magnitude, depth and coordinates, normalized UTC timestamps, and a derived UTC day and depth band. CHECK constraints protect magnitudes, coordinates and depth bands. A second table, `provenance`, preserves the query settings, archive fingerprint and removal counts. The pipeline reconciles depth counts and checks integrity before replacing the destination database.
4. **SQLite → Dash and Plotly.** Changing the magnitude slider or depth checklist executes a new read-only parameterized SQL query. A callback returns a time series, depth-band count bars and an event-level scatter plot, plus the count, maximum magnitude and median depth. Counts are zero-filled for dates with no matches within a nonempty selection. A completely empty result displays a message in each chart.

The fixed archive was generated by USGS on December 10, 2026 at 19:09:29 UTC. A later live request returned 1,003 events in the same window. USGS can revise historical records. The poster, dashboard defaults and discussion all use the 968-event archive.

## Files

| Path | Purpose |
|---|---|
| `Earthquake_Explorer.ipynb` | Complete, self-contained project and in-notebook app |
| `data_pipeline.py`, `app.py`, `assets/style.css` | Standalone ingestion, cleaning and database code, Dash app, responsive layout |
| `data/` | Archived response, structured SQLite database and machine-readable audit |
| `docs/` | Screenshot of the running dashboard and high-resolution chart exports |
| `presentation/` | Digital poster in PDF and editable PowerPoint formats, plus the three-person presentation guide |
| `tests/` | Checks for ingestion, data integrity and chart counts against independent SQL |
