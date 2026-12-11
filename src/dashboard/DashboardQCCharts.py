"""Select QC metrics and prepare figures from the published QC percentiles."""

from __future__ import annotations

import re

import pandas as pd


PERCENTILES = ("p05", "p25", "p50", "p75", "p95")
ACQUISITION = "acquisition"
SEARCH = "raw_identification"
FEATURES = "psm_features"


def select_metrics(metrics: pd.DataFrame, layer: str) -> pd.DataFrame:
    """Select finite measurements, keeping each sample and fraction separate."""
    rows = metrics.loc[
        metrics["layer"].eq(layer)
        & metrics["sample_name"].ne("")
        & metrics["status"].eq("available")
    ].copy()
    rows["number"] = pd.to_numeric(rows["value"], errors="coerce")
    return rows.loc[rows["number"].notna() & rows["number"].abs().lt(float("inf"))]


def bar_series(
    rows: pd.DataFrame,
    metric: str,
    group: str = "all",
    name: str = "",
) -> dict[str, object]:
    """Make a series from one measured value per sample and fraction."""
    selected = rows.loc[rows["metric_name"].eq(metric) & rows["group"].eq(group)]
    points = []
    for (sample, fraction), values in selected.groupby(["sample_name", "fraction_id"], sort=False):
        numbers = values["number"].unique()
        if len(numbers) == 1:
            points.append({"sample": sample, "fraction": fraction, "value": float(numbers[0])})
    return {"name": name, "points": points}


def box_series(rows: pd.DataFrame, metric: str, group: str = "all",
               name: str = "") -> dict[str, object]:
    """Use the five published percentiles from a single source for each box."""
    names = [f"{metric}_{percentile}" for percentile in PERCENTILES]
    selected = rows.loc[rows["metric_name"].isin(names) & rows["group"].eq(group)]
    points = []
    acquisitions = selected.groupby(["sample_name", "fraction_id", "source_file"], sort=False)
    for key, values in acquisitions:
        sample, fraction, source = key
        if set(values["metric_name"]) != set(names) or values["metric_name"].duplicated().any():
            continue
        percentiles = values.set_index("metric_name").loc[names, "number"].tolist()
        points.append({
            "sample": sample,
            "fraction": fraction,
            "source": source.rsplit("/", 1)[-1],
            "percentiles": percentiles,
        })
    return {"name": name or group, "points": points}


def best_box(rows: pd.DataFrame, metric: str, group: str, unit: str) -> dict[str, object]:
    """Prepare one box series and its units, with an empty series when unavailable."""
    return {"type": "box", "unit": unit, "series": [box_series(rows, metric, group)]}


def category_label(name: str, source: str) -> str:
    """Identify the source when a chart compares multiple sources."""
    return f"{source} · {name}" if source else name


def missed_cleavage_series(rows: pd.DataFrame, source: str) -> list[dict[str, object]]:
    """Group published PSM counts by 0, 1, or at least 2 missed sites."""
    counts = rows.loc[rows["group"].eq("all")].copy()
    counts["missed"] = pd.to_numeric(counts["metric_name"].str.extract(
        r"^feature_missed_cleavages_(\d+)_psm_count$", expand=False
    ))
    counts = counts.dropna(subset=["missed"])
    counts["category"] = counts["missed"].clip(upper=2)
    by_acquisition = (
        counts.groupby(["sample_name", "fraction_id", "category"], sort=False)["number"]
        .sum().unstack(fill_value=0).reindex(columns=[0, 1, 2], fill_value=0)
    )
    return [
        {
            "name": category_label(label, source),
            "points": [
                {"sample": sample, "fraction": fraction, "value": float(value)}
                for (sample, fraction), value in by_acquisition[category].items()
            ],
        }
        for category, label in enumerate(("0", "1", "2+"))
    ]


def chart_data(metrics: pd.DataFrame) -> dict[str, dict[str, object]]:
    """Prepare the requested acquisition, search and feature QC plots."""
    acquisition = select_metrics(metrics, ACQUISITION)
    search = select_metrics(metrics, SEARCH)
    features = select_metrics(metrics, FEATURES)
    searches = list(search.groupby("search_engine", sort=True))
    feature_groups = features.groupby(["search_engine", "source_process"], sort=True)
    feature_sets = [(f"{engine} · {route}", rows) for (engine, route), rows in feature_groups]
    charts: dict[str, dict[str, object]] = {}
    bars = (
        ("duration", acquisition, "acquisition_duration", "min"),
        ("ms1-rate", acquisition, "ms1_scan_rate", "scans/s"),
        ("ms2-rate", acquisition, "ms2_scan_rate", "scans/s"),
    )
    for name, rows, metric, unit in bars:
        charts[name] = {"type": "bar", "unit": unit, "series": [bar_series(rows, metric)]}
    charts["candidate-psms"] = {"type": "bar", "unit": "Candidate PSMs", "series": [
        bar_series(rows, "candidate_psm_count", name=engine) for engine, rows in searches
    ]}

    score_types = metrics.loc[
        metrics["layer"].eq(SEARCH)
        & metrics["metric_name"].eq("search_score_type")
        & metrics["status"].eq("available"),
        "value",
    ].unique()
    charts["tic"] = best_box(acquisition, "total_ion_current", "all", "Intensity")
    score_unit = score_types[0] if len(score_types) == 1 else "Search score"
    charts["score"] = {"type": "box", "unit": score_unit, "series": [
        box_series(rows, "search_score", name=engine) for engine, rows in searches
    ]}
    for name, metric, unit in (
        ("delta-rt", "feature_delta_rt_loess_real_absolute", "min"),
        ("delta-mass", "feature_mass_error_ppm_signed", "ppm"),
        ("entropy", "feature_unweighted_spectral_entropy", "Similarity"),
    ):
        charts[name] = {"type": "box", "unit": unit, "series": [
            box_series(rows, metric, "target", label) for label, rows in feature_sets
        ]}

    charts.update(category_charts(search, searches, feature_sets))
    return charts


def category_charts(search, searches, feature_sets):
    """Prepare charge and cleavage distributions from per-source QC counts."""
    charges: set[int] = set()
    for group in search.loc[search["metric_name"].eq("precursor_charge_count"), "group"]:
        match = re.fullmatch(r"all:z(\d+)", group)
        if match:
            charges.add(int(match[1]))
    charge_chart = {"type": "bar", "unit": "Top hits", "series": [
        bar_series(
            rows, "precursor_charge_count", f"all:z{charge}",
            category_label(f"{charge}+", engine if len(searches) > 1 else ""),
        )
        for engine, rows in searches for charge in sorted(charges)
    ]}
    category_sets = [(label if len(feature_sets) > 1 else "", rows)
                     for label, rows in feature_sets]
    cleavage_chart = {"type": "bar", "unit": "PSMs", "series": [
        bar_series(
            rows,
            f"feature_cleavage_specificity_{category}_psm_count",
            name=category_label(title, source),
        )
        for source, rows in category_sets
        for category, title in (("full", "Fully specific"), ("semi", "Semi-specific"),
                                ("none", "Non-specific"))
    ]}
    missed_chart = {
        "type": "bar",
        "unit": "PSMs",
        "series": [series for source, rows in category_sets
                   for series in missed_cleavage_series(rows, source)],
    }
    return {"charge": charge_chart, "cleavage": cleavage_chart, "missed-cleavages": missed_chart}
