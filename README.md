# Irish Crime Analytics — station workload, segmentation and forecasting

**Question:** Which Garda stations carry the most recorded-crime workload,
how is that workload concentrated, and can simple models forecast it well
enough to prioritise attention?

Six notebooks take CSO recorded-crime data by Garda station (table CJA07,
2003–2024) through API ingestion, concentration and geographic analysis, a
workload/growth prioritisation index for all 564 stations, KMeans station
segmentation, a SQL analytical warehouse (4 dimensions, 2 facts, 5 views,
15 queries), and forecasting evaluated against a naive baseline, exporting
BI-ready CSVs to `data/`.

## Data source

CSO PxStat table **CJA07** (recorded crime by Garda station and offence
group), pulled via the PxStat API in notebook 01. This is CSO
recorded-crime data by Garda station, not Garda operational/internal data.

Structured dataset: **173,712 rows = 564 stations × 14 offence groups ×
22 years (2003–2024)**, no duplicates or nulls, 22.38% zero-incident
records. The 13.5MB structured CSV is not committed because of size;
`data/README.md` explains how to regenerate it from the API (notebook 01).
The smaller analysis and BI-ready CSVs are committed in `data/`.

Division labels: the raw data carries 41 `station_division` labels because
13 are "Co <county>, <division>" naming variants on 15 stations;
normalising them gives **28 divisions**, used throughout the project.

## Pipeline / run order

```bash
pip install -r requirements.txt
# run notebooks 01 -> 06 in order (01 pulls the CSO API and writes the
# structured CSV; later notebooks read it and the committed CSVs)
export PGPASSWORD='<redacted>'   # notebook 04 only, optional (see below)
python scripts/build_exports.py data/ireland_crime_structured_dataset.csv data
```

1. `01_Data_Ingestion_And_Exploration` — CSO CJA07 API ingestion, structuring, quality checks
2. `02_Risk_Metrics_and_Geographic_Profile` — concentration, geography, workload/growth index v1
3. `03_Station_Strategy_Clustering` — KMeans (k=4) station segmentation
4. `04_SQL_Warehouse_Business_Queries` — SQL staging → dimensions/facts/views, 15 analytical queries, BI exports
5. `05_Forecasting_Early_Warning` — national/cluster/station forecasts vs naive baseline; rule-based flags
6. `06_Workload_Growth_Index_v2` — index v2 for all 564 stations; priority scenarios

`scripts/build_exports.py` rebuilds every committed CSV in `data/` from
the structured dataset in one run.

**Notebook 04 engine selection:** if `PGPASSWORD` is set in the
environment, it connects to a local PostgreSQL server (database
`garda_crime_db`, password from the environment — never hard-coded).
If `PGPASSWORD` is not set — the normal case in Google Colab, where no
local PostgreSQL exists — it falls back to embedded **DuckDB**
(pip-installed on demand in Colab) and runs the same SQL in-process.
The setup cell prints which engine actually ran; DuckDB output is never
labelled as PostgreSQL. Primary keys are created on both paths; foreign
keys are added on the PostgreSQL path (DuckDB cannot add FK constraints
with `ALTER TABLE`).

## Running the notebooks (Colab or local)

Every notebook starts with a small bootstrap cell instead of hard-coding
`../data/...`. Colab runtime uploads are per-session — they vanish when
the runtime ends, which breaks the next notebook — so the bootstrap uses
Google Drive as the persistent source:

- **Google Colab:** just **Run all**. If no CSVs are in the runtime, the
  bootstrap mounts Google Drive automatically — approve the mount **once
  per runtime** — and `data_path("file.csv")` then finds each file
  anywhere in My Drive (exact filename, preferring the
  `Irish Crime Analytics` project / `data/` folders). **No uploads
  needed**, as long as the CSVs exist somewhere in Drive.
- **Local clone:** keep the repo layout (`notebooks/` beside `data/`),
  `pip install -r requirements.txt`, run 01 → 06. Notebook 01 writes the
  structured CSV into `data/`; no Drive code runs locally.

Reads go through `data_path("file.csv")` (searched and cached); writes go
to `DATA_DIR / "file.csv"`. If a file is genuinely missing, the error
says where it searched.

## Headline findings

- **Concentration:** the top 10 stations account for 21.2% of all
  recorded incidents 2003–2024, the top 20 for 32.6% and the **top 50
  for 56.6%** (2020–2024 basis: 22.6% / 34.3% / 57.0%). The top 116
  stations account for 79.9% of recent incidents; the 117th crosses 80%
  (SQL Pareto query, notebook 04 Q6).
- **Geography:** Dublin (the six D.M.R. divisions in this dataset) =
  39.4% of all incidents (39.7% recent); Cork 9.8%, Limerick 5.6%,
  Galway 4.1%, across 28 normalised divisions.
- **Offence mix:** top 3 offence groups = 56.2% of all incidents, top 5
  = 76.5%, top 10 = 97.7% (road/traffic and theft largest).
- **Scale:** Store Street is the highest-workload station with 53,759
  incidents over 2020–2024 (≈10,800/year); the largest single
  station-year in the data is 15,502.
- **Segmentation:** KMeans k=4 on 8 station features (silhouette 0.203,
  tied with k=7 — weak separation; pragmatic segments, not natural
  types). National Workhorses: 184 stations, 1,216,593 recent incidents
  (85.3%); Emerging Growth: 192 stations, 92,457 (6.5%); Low-Volume
  Rural: 150 stations, 59,192 (4.2%); Specialised Baseline: 38 stations,
  57,268 (4.0%); total 1,425,510. The "Emerging Growth" cluster's mean
  station growth is negative — the label reflects its relative profile.
- **Forecasting — the naive baseline won.** National holdout 2021–2024:
  **naive MAE 3,680 (MAPE 1.3%) beats Prophet MAE 20,210 (MAPE 7.1%)**.
  One-step-ahead ARIMA(1,1,0) MAE 4,874, ARIMA(2,1,2) 8,187 and ETS Holt
  damped 9,881 also lose to naive (`data/forecast_holdout_comparison.csv`).
  On a flat post-2020 national series, carrying the last value forward
  is the benchmark any future model here has to beat. Cluster Prophet
  MAPEs range from 6.7% (National Workhorses) to 48.5% (Emerging
  Growth); station auto_arima forecasts cover the top-50 index-v1
  stations, and the rule-based early-warning flags fire on 40 of those
  50 pre-selected stations, so they work as a review-sorting device.
- **"Emerging Pressure" is a null result:** 0 stations are both in the
  Emerging Growth cluster and carry both early-warning flags, because
  the flags cover only the top-50 index-v1 stations, none of which are
  in that cluster. The two systems cannot overlap as built, so no
  watchlist is presented (notebook 06).

## Prioritisation index

**v1** (notebook 02) = 0.6·min–max-normalised recent volume (2020–2024)
+ 0.4·min–max-normalised growth vs 2015–2019, scored for all 564
stations.

**v2** (notebook 06) = 0.35·recent_norm + 0.25·growth_norm +
0.20·trend_growth_norm + 0.20·diversity_norm, where trend growth is a
per-station OLS trend proxy from 2020–2024 annual totals (predicted 2025
vs recent annual average, capped and small-base-shrunk, computed for
**all 564 stations**) and diversity = 1 − HHI. Top of the v2 ranking:
Store Street, Pearse Street, Blanchardstown, Tallaght, Bridewell Dublin,
then Waterford as the highest non-Dublin station. Weight sensitivity is
in `data/v2_weight_sensitivity.csv` (top-20 overlap 14–16/20 under
alternative weights; dropping diversity changes ranks most).

**Caveats:** this is a workload/growth prioritisation index, **not
per-capita risk** — there is no population, staffing, severity or
catchment denominator in the source. Min–max scaling on skewed volumes
compresses most stations towards zero; weights are judgement weights;
the recent window includes COVID-distorted years unadjusted; the trend
proxy is a simple linear extrapolation, not a validated forecast.

## Limitations

- Recorded incidents reflect reporting/recording practice, not
  necessarily true crime volume; offence groups are unweighted by
  severity.
- No population/staffing data, so no per-capita or per-officer rates;
  division/county geography is derived from station labels, with
  combined divisions (e.g. Kilkenny/Carlow) kept combined. The 28
  normalised division labels are what this dataset contains, not a
  statement of An Garda Síochána's current official structure.
- Clustering separation is weak (silhouette 0.203) and its
  ANOVA/chi-square comparisons are partly circular — description, not
  independent validation.
- Forecasting evidence is a clear negative for complex models at
  national level: nothing beat the naive baseline on the 2021–2024
  holdout. Cluster forecasts have no cluster-level baselines yet,
  station forecasts have no rolling-origin backtest yet, and the
  early-warning flags have no outcome validation yet.
- The structured dataset is not committed (size); notebook 01
  regenerates it from the CSO API, and `scripts/build_exports.py`
  rebuilds the committed CSVs from it. Forecast and BI-export CSVs are
  written by notebooks 04–06 when they run.

## Roadmap

Planned enhancements, not yet built:

- **Power BI dashboard** — station workload, concentration, division and
  cluster pages built on the BI-ready exports in `data/` (the SQL
  warehouse views in notebook 04 are the intended source).
- **Azure data pipeline** — Azure Data Factory ingesting CSO CJA07
  releases into ADLS Gen2 (bronze/silver/gold), modelled into a SQL
  warehouse feeding the Power BI dashboard.
- **Automated refresh** — scheduled pipeline runs with data-quality
  checks as new CSO years are published, replacing the manual notebook
  run order.
- **Forecasting benchmarks** — cluster-level naive baselines,
  rolling-origin backtests for station forecasts, and outcome checking
  of the early-warning flags against later actuals; any new model must
  beat the naive MAE 3,680 holdout benchmark.
- **API / app** — the prioritisation index and station profiles served
  behind a FastAPI endpoint, with a small Streamlit explorer for
  station, division and cluster views.
