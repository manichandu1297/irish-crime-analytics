# Data

## Not committed: structured dataset (13.5MB)

`ireland_crime_structured_dataset.csv` (173,712 rows = 564 stations ×
14 offence groups × 22 years, 2003–2024) is not committed because of
size. Regenerate it with notebook 01, which pulls CSO PxStat table
**CJA07** from the PxStat API:

- Endpoint: `https://ws.cso.ie/public/api.restful/PxStat.Data.Cube_API.PxAPIv1/en/20/RC/CJA07`
- POST payload: `{"query": [], "response": {"format": "csv", "pivot": null, "codes": false}}` (full table as CSV)
- Notebook 01 then splits the station label into `station_code`,
  `station_name`, `station_division` and writes `year, station_code,
  station_name, station_division, offence_group_code,
  offence_group_name, incidents` to `data/`.

Note: raw `station_division` has 41 labels — 13 are "Co <county>,
<division>" naming variants. Normalise them to the 28 divisions as in
notebook 02 / `../scripts/build_exports.py` before aggregating by
division.

## Committed CSVs

All built by `../scripts/build_exports.py` from the structured dataset
(`python scripts/build_exports.py data/ireland_crime_structured_dataset.csv data`):

| File | Contents |
|---|---|
| `station_risk_metrics.csv` | Top 20 stations by workload/growth index v1 |
| `station_risk_metrics_full.csv` | All 564 stations, index v1 |
| `station_offence_metrics.csv` | 7,896 station × offence rows, 2015–2019 vs 2020–2024 windows |
| `station_strategy_master.csv` | KMeans k=4 cluster label + profile per station |
| `cluster_workload_summary.csv` | Cluster recent-incident totals/shares (sum 1,425,510) |
| `division_summary.csv` | Division (28) totals and shares |
| `national_yearly_totals.csv` | National recorded incidents by year, 2003–2024 |
| `forecast_holdout_comparison.csv` / `forecast_holdout_by_year.csv` | 2021–2024 holdout: naive vs ETS/ARIMA (one-step-ahead) and Prophet (multi-step) |
| `station_workload_index_v2.csv` | Index v2 for all 564 stations, with components |
| `v2_weight_sensitivity.csv` | Rank stability under alternative v2 weights |

## Written when the notebooks run

Notebooks 04–06 write their outputs into this folder: the SQL
warehouse's BI-ready exports (`bi_*.csv`), the forecast tables
(`national_forecasts.csv`, `cluster_forecasts.csv`,
`station_forecasts.csv`, `early_warning_stations.csv`) and the national
top-20 priority list (`priority_stations_national_top20.csv`).
