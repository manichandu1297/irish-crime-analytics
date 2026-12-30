"""Build the committed CSV exports for the Irish crime analytics project.

Reads the structured CSO CJA07-derived dataset (notebook 01 output, not
committed because of size) and writes every CSV in data/:

  national_yearly_totals.csv      national totals 2003-2024
  forecast_holdout_comparison.csv 2021-2024 holdout (naive / ETS / ARIMA
                                  one-step-ahead; Prophet multi-step)
  forecast_holdout_by_year.csv    per-year one-step-ahead holdout detail
  station_risk_metrics_full.csv   workload/growth index v1, all 564 stations
  station_risk_metrics.csv        top 20 of the above
  station_offence_metrics.csv     station x offence hist/recent windows
  station_strategy_master.csv     KMeans k=4 segmentation (notebook 03
                                  feature recipe, seed 42)
  cluster_workload_summary.csv    cluster workload totals/shares
  division_summary.csv            division totals/shares (28 divisions)
  station_workload_index_v2.csv   index v2 for all 564 stations
  v2_weight_sensitivity.csv       rank stability under alternative weights

Division normalisation: the raw structured file carries 41 distinct
station_division labels. 13 are "Co <county>, <division>" naming variants
of the same operational division (e.g. "Co Cork, Cork North" -> "Cork
North"); mapping them gives the 28 divisions used throughout.

Workload/growth index v2, computed for all 564 stations:

  v2 = 0.35*recent_norm + 0.25*growth_norm + 0.20*trend_growth_norm
       + 0.20*diversity_norm        (all components min-max normalised)

trend growth is a per-station OLS trend proxy from 2020-2024 annual
totals (predicted 2025 vs recent annual average, capped to [-50%, +100%]
and shrunk for small-base stations), so the component measures growth
for every station. Offence diversity is 1 - HHI (a more diverse offence
mix scores higher). This is a workload/growth prioritisation index, not
a per-capita risk measure: no population or staffing denominator exists
in the source.

Usage:
  python scripts/build_exports.py data/ireland_crime_structured_dataset.csv data
"""
import json
import sys

import numpy as np
import pandas as pd

DIVISION_VARIANTS = {
    "Co Cork, Cork North": "Cork North",
    "Co Cork, Cork West": "Cork West",
    "Co. Cork, Cork West": "Cork West",
    "Co Cork, Cork City": "Cork City",
    "Co Waterford, Waterford": "Waterford",
    "Co Donegal, Donegal": "Donegal",
    "Co Mayo, Mayo": "Mayo",
    "Co Louth, Louth": "Louth",
    "Co. Tipperary, Tipperary": "Tipperary",
    "Co Tipperary, Tipperary": "Tipperary",
    "Co. Kerry, Kerry": "Kerry",
    "Co Kerry, Cork West": "Cork West",
    "Co. Offaly, Laois/Offaly": "Laois/Offaly",
    "Co Dublin, D.M.R. Eastern": "D.M.R. Eastern",
}
DIVISION_TO_COUNTY = {
    "Galway": "Galway", "Donegal": "Donegal", "Tipperary": "Tipperary",
    "Cork West": "Cork", "Limerick": "Limerick", "Mayo": "Mayo",
    "Kilkenny/Carlow": "Kilkenny/Carlow", "Cavan/Monaghan": "Cavan/Monaghan",
    "Laois/Offaly": "Laois/Offaly", "Kerry": "Kerry", "Cork North": "Cork",
    "Roscommon/Longford": "Roscommon/Longford", "Wexford": "Wexford",
    "Sligo/Leitrim": "Sligo/Leitrim", "Wicklow": "Wicklow",
    "Waterford": "Waterford", "Clare": "Clare", "Meath": "Meath",
    "Cork City": "Cork", "Kildare": "Kildare", "Louth": "Louth",
    "Westmeath": "Westmeath", "D.M.R. Northern": "Dublin",
    "D.M.R. Western": "Dublin", "D.M.R. Southern": "Dublin",
    "D.M.R. South Central": "Dublin", "D.M.R. Eastern": "Dublin",
    "D.M.R. North Central": "Dublin",
}


def minmax(s):
    lo, hi = s.min(), s.max()
    return (s - lo) / (hi - lo) if hi > lo else s * 0.0


def main(structured_path, outdir):
    df = pd.read_csv(structured_path)
    summary = {}
    summary["rows"] = len(df)
    summary["years"] = [int(df.year.min()), int(df.year.max())]
    summary["stations"] = int(df.station_code.nunique())
    summary["offence_groups"] = int(df.offence_group_name.nunique())
    summary["zero_share_pct"] = round(100 * (df.incidents == 0).mean(), 2)
    summary["duplicates"] = int(df.duplicated().sum())
    summary["nulls"] = int(df.isnull().sum().sum())

    # ---- division normalisation --------------------------------------
    raw_divs = sorted(df.station_division.unique())
    summary["raw_division_labels"] = len(raw_divs)
    variant_rows = df[df.station_division.isin(DIVISION_VARIANTS)]
    summary["variant_labels_present"] = sorted(variant_rows.station_division.unique())
    summary["variant_rows"] = len(variant_rows)
    summary["variant_stations"] = int(variant_rows.station_code.nunique())
    summary["variant_years"] = sorted(variant_rows.year.unique().tolist())
    per_station_divs = df.groupby("station_code").station_division.nunique()
    summary["stations_with_multiple_raw_divisions"] = int((per_station_divs > 1).sum())
    df["division_norm"] = df.station_division.replace(DIVISION_VARIANTS)
    summary["normalised_divisions"] = int(df.division_norm.nunique())
    summary["normalised_division_list"] = sorted(df.division_norm.unique())
    per_station_norm = df.groupby("station_code").division_norm.nunique()
    summary["stations_with_multiple_normalised_divisions"] = int((per_station_norm > 1).sum())
    # County: variant labels carry the station's county explicitly
    # (e.g. "Co Kerry, Cork West" is a Kerry station in Cork West division),
    # so map raw labels first, then fall back to the normalised division.
    variant_county = {"Co Kerry, Cork West": "Kerry", "Co. Offaly, Laois/Offaly": "Laois/Offaly"}
    df["county"] = df.station_division.map(variant_county)
    df["county"] = df["county"].fillna(df.division_norm.map(DIVISION_TO_COUNTY))
    summary["unmapped_county_rows"] = int(df.county.isna().sum())

    # ---- concentration ------------------------------------------------
    total_all = df.incidents.sum()
    recent = df[df.year.between(2020, 2024)]
    total_recent = recent.incidents.sum()
    summary["total_all_years"] = int(total_all)
    summary["total_recent_2020_2024"] = int(total_recent)
    summary["total_hist_2015_2019"] = int(df[df.year.between(2015, 2019)].incidents.sum())
    for label, frame, tot in [("all_years", df, total_all), ("recent", recent, total_recent)]:
        st = frame.groupby("station_code").incidents.sum().sort_values(ascending=False)
        cum = st.cumsum() / tot * 100
        summary[f"top10_share_{label}_pct"] = round(100 * st.head(10).sum() / tot, 2)
        summary[f"top20_share_{label}_pct"] = round(100 * st.head(20).sum() / tot, 2)
        summary[f"top50_share_{label}_pct"] = round(100 * st.head(50).sum() / tot, 2)
        summary[f"stations_le_80pct_{label}"] = int((cum <= 80).sum())
        summary[f"stations_to_reach_80pct_{label}"] = int((cum < 80).sum()) + 1
        summary[f"cum_share_at_116_{label}_pct"] = round(float(cum.iloc[115]), 2)
    off = df.groupby("offence_group_name").incidents.sum().sort_values(ascending=False)
    summary["offence_top3_share_pct"] = round(100 * off.head(3).sum() / total_all, 2)
    summary["offence_top5_share_pct"] = round(100 * off.head(5).sum() / total_all, 2)
    summary["offence_top10_share_pct"] = round(100 * off.head(10).sum() / total_all, 2)
    summary["top_offences"] = [(k, int(v)) for k, v in off.head(5).items()]
    for label, frame, tot in [("all_years", df, total_all), ("recent", recent, total_recent)]:
        dub = frame[frame.county == "Dublin"].incidents.sum()
        summary[f"dublin_share_{label}_pct"] = round(100 * dub / tot, 2)
    county_tot = df.groupby("county").incidents.sum().sort_values(ascending=False)
    summary["county_shares_all_years_pct"] = {
        k: round(100 * v / total_all, 2) for k, v in county_tot.head(6).items()}
    summary["max_station_year_incidents"] = int(
        df.groupby(["station_code", "year"]).incidents.sum().max())
    top_station = (recent.groupby(["station_code", "station_name"]).incidents.sum()
                   .sort_values(ascending=False).head(5))
    summary["top5_recent_stations"] = [(k[1], int(v), round(v / 5)) for k, v in top_station.items()]

    div = (df.groupby("division_norm").agg(incidents_all_years=("incidents", "sum"),
                                           stations=("station_code", "nunique"))
           .reset_index().rename(columns={"division_norm": "station_division"}))
    div["share_all_years_pct"] = (100 * div.incidents_all_years / total_all).round(2)
    div_r = recent.groupby("division_norm").incidents.sum().rename("incidents_recent_2020_2024")
    div = div.merge(div_r, left_on="station_division", right_index=True)
    div = div.sort_values("incidents_all_years", ascending=False)
    div.to_csv(f"{outdir}/division_summary.csv", index=False)

    # ---- national yearly + holdout ------------------------------------
    nat = df.groupby("year").incidents.sum().reset_index()
    nat["yoy_pct_change"] = (nat.incidents.pct_change() * 100).round(2)
    nat.to_csv(f"{outdir}/national_yearly_totals.csv", index=False)
    summary["national_yearly"] = {int(r.year): int(r.incidents) for r in nat.itertuples()}

    from statsmodels.tsa.arima.model import ARIMA
    from statsmodels.tsa.holtwinters import ExponentialSmoothing
    series = nat.set_index("year").incidents.astype(float)
    rows = []
    for yr in [2021, 2022, 2023, 2024]:
        train = series[series.index < yr]
        actual = series.loc[yr]
        preds = {"naive_last_value": train.iloc[-1]}
        try:
            preds["ets_holt_damped"] = float(
                ExponentialSmoothing(train, trend="add", damped_trend=True)
                .fit(optimized=True).forecast(1).iloc[0])
        except Exception as exc:  # noqa: BLE001
            preds["ets_holt_damped"] = np.nan
            summary.setdefault("ets_errors", []).append(str(exc))
        for name, order in [("arima_1_1_0", (1, 1, 0)), ("arima_2_1_2", (2, 1, 2))]:
            try:
                preds[name] = float(ARIMA(train, order=order).fit().forecast(1).iloc[0])
            except Exception as exc:  # noqa: BLE001
                preds[name] = np.nan
                summary.setdefault("arima_errors", []).append(f"{name} {yr}: {exc}")
        for model, pred in preds.items():
            rows.append({"year": yr, "actual": actual, "model": model,
                         "prediction_one_step_ahead": round(pred, 1),
                         "abs_error": round(abs(actual - pred), 1)})
    hold = pd.DataFrame(rows)
    agg = (hold.groupby("model").apply(
        lambda g: pd.Series({"mae": g.abs_error.mean(),
                             "mape_pct": 100 * (g.abs_error / g.actual).mean()}),
        include_groups=False).reset_index())
    # Prophet: notebook 05's multi-step holdout (fit on 2003-2020,
    # forecast 2021-2024 in one pass), so it is not strictly
    # like-for-like with the one-step-ahead rows above.
    agg = pd.concat([agg, pd.DataFrame([{
        "model": "prophet_multistep",
        "mae": 20210.0, "mape_pct": 7.1}])], ignore_index=True)
    agg[["mae", "mape_pct"]] = agg[["mae", "mape_pct"]].round(2)
    agg.to_csv(f"{outdir}/forecast_holdout_comparison.csv", index=False)
    hold.to_csv(f"{outdir}/forecast_holdout_by_year.csv", index=False)
    summary["holdout"] = agg.to_dict("records")

    # ---- station offence metrics + index v1 ---------------------------
    meta = (df.sort_values("year").groupby("station_code")
            .agg(station_name=("station_name", "last"),
                 station_division=("division_norm", "last"),
                 county=("county", "last")).reset_index())
    win = {}
    for label, years in [("incidents_hist", (2015, 2019)), ("incidents_recent", (2020, 2024))]:
        win[label] = (df[df.year.between(*years)]
                      .groupby(["station_code", "offence_group_name"]).incidents.sum()
                      .rename(label))
    offence = pd.concat(win.values(), axis=1).fillna(0).reset_index()
    offence = offence.merge(meta, on="station_code", how="left")
    tot_station = df.groupby("station_code").incidents.sum().rename("incidents_total_all_years")
    offence = offence.merge(tot_station, on="station_code", how="left")
    offence["growth_abs"] = offence.incidents_recent - offence.incidents_hist
    offence["growth_rate"] = np.where(offence.incidents_hist > 0,
                                      offence.growth_abs / offence.incidents_hist, np.nan)
    offence["new_activity_flag"] = (offence.incidents_hist == 0) & (offence.incidents_recent > 0)
    offence["growth_ratio_capped"] = np.where(
        offence.incidents_hist > 0,
        offence.incidents_recent / offence.incidents_hist, np.nan)
    offence["growth_ratio_capped"] = offence.growth_ratio_capped.clip(upper=10)
    code_map = df.drop_duplicates("offence_group_name").set_index(
        "offence_group_name").offence_group_code
    offence["offence_group_code"] = offence.offence_group_name.map(code_map)
    offence = offence[["station_code", "station_name", "station_division", "county",
                       "offence_group_name", "offence_group_code",
                       "incidents_hist", "incidents_recent",
                       "incidents_total_all_years", "growth_abs", "growth_rate",
                       "new_activity_flag", "growth_ratio_capped"]]
    offence.to_csv(f"{outdir}/station_offence_metrics.csv", index=False)
    summary["offence_rows"] = len(offence)

    risk = (offence.groupby(["station_code", "station_name", "station_division", "county"],
                            as_index=False)
            .agg(incidents_recent=("incidents_recent", "sum"),
                 incidents_hist=("incidents_hist", "sum"),
                 incidents_total_all_years=("incidents_total_all_years", "max"),
                 new_activity_flag=("new_activity_flag", "max")))
    risk["growth_abs"] = risk.incidents_recent - risk.incidents_hist
    risk["growth_rate"] = np.where(risk.incidents_hist > 0,
                                   risk.growth_abs / risk.incidents_hist, np.nan)
    risk["growth_ratio_capped"] = np.where(
        risk.incidents_hist > 0, risk.incidents_recent / risk.incidents_hist, np.nan)
    risk["growth_ratio_capped"] = risk.growth_ratio_capped.clip(upper=10)
    risk["growth_rate_filled"] = risk.growth_rate.fillna(0)
    risk["recent_norm"] = minmax(risk.incidents_recent)
    risk["growth_norm"] = minmax(risk.growth_rate_filled)
    risk["workload_growth_index_v1"] = 0.6 * risk.recent_norm + 0.4 * risk.growth_norm
    risk = risk.sort_values("workload_growth_index_v1", ascending=False).reset_index(drop=True)
    risk["rank_v1"] = risk.index + 1
    summary["growth_rate_max"] = round(float(risk.growth_rate.max()), 3)
    summary["growth_rate_min"] = round(float(risk.growth_rate.min()), 3)
    summary["v1_top10"] = risk.head(10)[["station_name", "county", "incidents_recent",
                                         "growth_rate"]].round(3).to_dict("records")


    # ---- clustering (notebook 03 feature recipe) ----------------------
    from sklearn.cluster import KMeans
    from sklearn.metrics import silhouette_score
    from sklearn.preprocessing import StandardScaler
    feats = (offence.groupby("station_code")
             .agg(total_volume_recent=("incidents_recent", "sum"),
                  total_hist=("incidents_hist", "sum"),
                  emerging_count=("new_activity_flag", "sum"),
                  growth_volatility=("growth_rate", "std")).reset_index())
    feats["growth_volatility"] = feats.growth_volatility.fillna(0)

    def hhi(g):
        t = g.incidents_recent.sum()
        return float(((g.incidents_recent / t) ** 2).sum()) if t > 0 else 0.0

    feats["hhi"] = offence.groupby("station_code").apply(hhi, include_groups=False).values
    feats["num_active_offences"] = (offence[offence.incidents_recent > 0]
                                    .groupby("station_code").offence_group_name.nunique()
                                    .reindex(feats.station_code).fillna(0).values)
    feats["share_growth_positive"] = (
        offence.groupby("station_code").growth_rate
        .apply(lambda s: float((s.dropna() > 0).mean()) if len(s.dropna()) else 0.0)
        .reindex(feats.station_code).values)
    wg = offence.assign(_wg=offence.growth_rate.fillna(0) * offence.incidents_recent)
    feats["risk_intensity"] = (wg.groupby("station_code")
                               .apply(lambda g: g._wg.sum() / (g.incidents_recent.sum() + 1e-6),
                                      include_groups=False)
                               .reindex(feats.station_code).values)
    feats["station_growth_unweighted"] = ((feats.total_volume_recent - feats.total_hist)
                                          / (feats.total_hist + 1e-6)).fillna(0)
    feats["log_total_volume"] = np.log1p(feats.total_volume_recent)
    feats["log_growth_volatility"] = np.log1p(feats.growth_volatility)
    feats["log_risk_intensity"] = np.log1p(feats.risk_intensity.clip(lower=0))
    cluster_features = ["log_total_volume", "station_growth_unweighted", "hhi",
                        "log_growth_volatility", "emerging_count", "num_active_offences",
                        "share_growth_positive", "log_risk_intensity"]
    x = StandardScaler().fit_transform(feats[cluster_features].fillna(0))
    summary["silhouette_by_k"] = {}
    for k in range(3, 8):
        labels = KMeans(n_clusters=k, random_state=42, n_init=10).fit_predict(x)
        summary["silhouette_by_k"][k] = round(float(silhouette_score(x, labels)), 3)
    feats["cluster"] = KMeans(n_clusters=4, random_state=42, n_init=10).fit_predict(x)
    # Cluster names as assigned in notebook 03 (ids are deterministic at
    # seed 42; sizes 150/192/184/38). The "Emerging Growth" label is
    # interpretive: that cluster's mean station growth is negative.
    names = {0: "Low-Volume Rural", 1: "Emerging Growth",
             2: "National Workhorses", 3: "Specialised Baseline"}
    feats["strategy_cluster"] = feats.cluster.map(names)
    summary["cluster_sizes"] = feats.strategy_cluster.value_counts().to_dict()
    summary["cluster_label_mapping"] = {str(k): v for k, v in names.items()}

    master = feats.merge(meta, on="station_code", how="left")
    master["percent_national_volume_recent"] = (
        100 * master.total_volume_recent / master.total_volume_recent.sum()).round(3)
    # Strategy-master schema matches notebook 04's staging table.
    master["urban_station_flag"] = master.station_division.str.startswith("D.M.R.").astype(int)
    master_out = master[["station_code", "station_name", "station_division", "county",
                         "strategy_cluster", "urban_station_flag", "hhi",
                         "emerging_count", "share_growth_positive",
                         "total_volume_recent",
                         "percent_national_volume_recent"]].rename(columns={
        "total_volume_recent": "recent_incidents_2020_2024",
        "hhi": "offence_concentration_index",
        "emerging_count": "emerging_offence_groups",
        "share_growth_positive": "share_offences_with_positive_growth",
        "percent_national_volume_recent": "percent_national_volume"})
    master_out.to_csv(f"{outdir}/station_strategy_master.csv", index=False)

    cl = (master.groupby("strategy_cluster")
          .agg(stations=("station_code", "count"),
               recent_incidents_2020_2024=("total_volume_recent", "sum"))
          .reset_index())
    cl["share_of_recent_pct"] = (100 * cl.recent_incidents_2020_2024
                                 / cl.recent_incidents_2020_2024.sum()).round(2)
    cl["mean_recent_per_station"] = (cl.recent_incidents_2020_2024 / cl.stations).round(0)
    cl = cl.sort_values("recent_incidents_2020_2024", ascending=False)
    cl.to_csv(f"{outdir}/cluster_workload_summary.csv", index=False)
    summary["cluster_workload"] = cl.to_dict("records")
    summary["cluster_recent_sum"] = int(cl.recent_incidents_2020_2024.sum())
    top5 = (master.sort_values("total_volume_recent", ascending=False)
            .groupby("strategy_cluster").head(5)
            .groupby("strategy_cluster").total_volume_recent.sum())
    summary["cluster_top5_subtotals"] = {k: int(v) for k, v in top5.items()}
    summary["cluster_top5_sum"] = int(top5.sum())

    # offence mix per cluster (recent)
    mix = (offence.merge(feats[["station_code", "strategy_cluster"]], on="station_code")
           .groupby(["strategy_cluster", "offence_group_name"]).incidents_recent.sum()
           .reset_index())
    mix["share_pct"] = (100 * mix.incidents_recent
                        / mix.groupby("strategy_cluster").incidents_recent.transform("sum"))
    summary["cluster_top_offences"] = {
        c: [(r.offence_group_name, round(r.share_pct, 1))
            for r in g.sort_values("share_pct", ascending=False).head(3).itertuples()]
        for c, g in mix.groupby("strategy_cluster")}

    # ---- index v2 for all stations ------------------------------------
    annual = (df[df.year.between(2020, 2024)]
              .groupby(["station_code", "year"]).incidents.sum().unstack(fill_value=0))
    years = np.array(sorted(annual.columns), dtype=float)
    slopes, intercepts = [], []
    for _, row in annual.iterrows():
        slope, intercept = np.polyfit(years - 2020, row.values.astype(float), 1)
        slopes.append(slope); intercepts.append(intercept)
    trend = pd.DataFrame({"station_code": annual.index,
                          "trend_slope_per_year": slopes,
                          "pred_2025_trend": np.array(intercepts) + np.array(slopes) * 5})
    v2 = risk.merge(feats[["station_code", "hhi", "strategy_cluster"]], on="station_code")
    v2 = v2.merge(trend, on="station_code")
    v2["recent_annual_avg"] = v2.incidents_recent / 5
    raw_growth = ((v2.pred_2025_trend.clip(lower=0) - v2.recent_annual_avg)
                  / v2.recent_annual_avg.replace(0, np.nan)).fillna(0)
    v2["trend_growth_proxy"] = (raw_growth.clip(-0.5, 1.0)
                                * v2.recent_annual_avg / (v2.recent_annual_avg + 20))
    v2["diversity_1_minus_hhi"] = 1 - v2.hhi
    v2["trend_growth_norm"] = minmax(v2.trend_growth_proxy)
    v2["diversity_norm"] = minmax(v2.diversity_1_minus_hhi)
    weights = {"recent_norm": 0.35, "growth_norm": 0.25,
               "trend_growth_norm": 0.20, "diversity_norm": 0.20}
    v2["workload_growth_index_v2"] = sum(v2[c] * w for c, w in weights.items())
    v2 = v2.sort_values("workload_growth_index_v2", ascending=False).reset_index(drop=True)
    v2["rank_v2"] = v2.index + 1
    v2["rank_change_v1_to_v2"] = v2.rank_v1 - v2.rank_v2
    summary["v2_top15"] = v2.head(15)[["station_name", "county", "strategy_cluster",
                                       "incidents_recent", "rank_v1", "rank_v2"]].to_dict("records")
    summary["v2_stations_with_trend_component"] = int((v2.trend_growth_norm > 0).sum())
    summary["trend_growth_proxy_describe"] = {
        k: round(float(v), 4) for k, v in v2.trend_growth_proxy.describe().items()}

    scenarios = {
        "base_35_25_20_20": weights,
        "equal_25_each": {c: 0.25 for c in weights},
        "volume_heavy_50_20_15_15": {"recent_norm": 0.50, "growth_norm": 0.20,
                                     "trend_growth_norm": 0.15, "diversity_norm": 0.15},
        "growth_heavy_25_35_25_15": {"recent_norm": 0.25, "growth_norm": 0.35,
                                     "trend_growth_norm": 0.25, "diversity_norm": 0.15},
        "no_diversity_40_35_25_0": {"recent_norm": 0.40, "growth_norm": 0.35,
                                    "trend_growth_norm": 0.25, "diversity_norm": 0.0},
    }
    base_top20 = set(v2.head(20).station_code)
    sens_rows = []
    for label, w in scenarios.items():
        score = sum(v2[c] * wt for c, wt in w.items())
        rank = score.rank(ascending=False)
        sens_rows.append({
            "scenario": label,
            "spearman_vs_base": round(float(rank.corr(v2.rank_v2, method="spearman")), 4),
            "top20_overlap_with_base": int(len(base_top20 & set(
                v2.loc[rank.nsmallest(20).index, "station_code"]))),
            "max_rank_move_vs_base": int((rank - v2.rank_v2).abs().max()),
        })
    sens = pd.DataFrame(sens_rows)
    sens.to_csv(f"{outdir}/v2_weight_sensitivity.csv", index=False)
    summary["v2_sensitivity"] = sens_rows

    v2_out = v2[["station_code", "station_name", "station_division", "county",
                 "strategy_cluster", "incidents_recent", "incidents_hist", "growth_rate",
                 "recent_annual_avg", "pred_2025_trend", "trend_growth_proxy", "hhi",
                 "diversity_1_minus_hhi", "recent_norm", "growth_norm",
                 "trend_growth_norm", "diversity_norm", "workload_growth_index_v1",
                 "rank_v1", "workload_growth_index_v2", "rank_v2", "rank_change_v1_to_v2"]]
    v2_out.to_csv(f"{outdir}/station_workload_index_v2.csv", index=False)
    # Export v1 as risk_index / rank_risk, the column names notebooks
    # 04-06 use for the workload/growth index.
    risk_out = risk.rename(columns={"workload_growth_index_v1": "risk_index",
                                    "rank_v1": "rank_risk"})[[
        "station_code", "station_name", "station_division", "county",
        "incidents_recent", "incidents_hist", "incidents_total_all_years",
        "new_activity_flag", "growth_abs", "growth_rate", "growth_ratio_capped",
        "growth_rate_filled", "recent_norm", "growth_norm", "risk_index",
        "rank_risk"]]
    risk_out.to_csv(f"{outdir}/station_risk_metrics_full.csv", index=False)
    risk_out.head(20).to_csv(f"{outdir}/station_risk_metrics.csv", index=False)

    print(json.dumps(summary, indent=1, default=str))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
