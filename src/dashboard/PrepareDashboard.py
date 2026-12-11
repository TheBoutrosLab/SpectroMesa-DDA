#!/usr/bin/env python3
"""Collect published SpectroMesa-DDA results for the Quarto dashboard."""

import argparse
import json
from pathlib import Path

import pandas as pd

from DashboardFiles import (
    ABUNDANCE_TABLES,
    PROTEIN_TABLE_PATTERN,
    collect_stage_files,
    file_entry,
    result_link,
    staged_result_path,
)
from DashboardPSMCounts import (
    cleavage_counts,
    count_chart,
    idxml_identifications,
    search_counts,
    unmodified,
)
from DashboardQCCharts import chart_data
from DashboardResourceUsage import collect_resources, collect_runtime


def read_table(path: Path, separator: str = "\t") -> pd.DataFrame:
    """Preserve text identifiers, including numeric sample and fraction IDs."""
    return pd.read_csv(path, sep=separator, dtype=str, keep_default_na=False)


def acquisition_rows(path: Path) -> list[dict[str, str]]:
    """Read the original acquisitions and display filenames without directory paths."""
    return [
        {"sample": row.sample_name.strip(), "fraction": row.fraction_id.strip(),
         "file": Path(row.path.strip()).name}
        for row in read_table(path, ",").itertuples(index=False)
    ]


def identification_summary(inputs: argparse.Namespace, combined: bool) -> tuple[dict, dict]:
    """Collect cohort peptide totals and combined PSM counts when requested."""
    search_root = next(
        root for root in inputs.stages if root.name.startswith("search-ProteomicMSMS-")
    )
    validation_root = next(
        root for root in inputs.stages if root.name.startswith("validate-ProteomicPSM-")
    )
    by_engine, charges = search_counts(
        read_table(inputs.search_ids, ","), search_root,
        read_table(inputs.acquisition_manifest, ","), combined,
    )
    validated = set()
    for source in read_table(inputs.filtered_ids, ",")["idXML"]:
        for identification, _ in idxml_identifications(staged_result_path(source, validation_root)):
            validated.update(
                unmodified(hit.get("sequence", "")) for hit in identification.findall("PeptideHit")
            )
    validated.discard("")
    totals = {"search_peptides": by_engine, "validated_peptides": len(validated)}
    if not combined:
        return totals, {}

    specificity, missed = cleavage_counts(read_table(inputs.feature_manifest, ","), validation_root)
    charge_states = sorted({charge for values in charges.values() for charge in values})
    charts = {
        "charge": count_chart(charges, [(charge, f"{charge}+") for charge in charge_states],
                              "Distinct top hits"),
        "cleavage": count_chart(specificity, [(2, "Fully specific"), (1, "Semi-specific"),
                                              (0, "Non-specific")], "Distinct PSMs"),
        "missed-cleavages": count_chart(missed, [(0, "0"), (1, "1"), (2, "2+")], "Distinct PSMs"),
    }
    return totals, charts


def assay_label(column: str, mode: str) -> str:
    """Show LFQ sample names and keep every TMT plex/channel assay distinct."""
    parts = column.split("|")[1:]
    if mode == "LFQ" and parts[1:] == ["ch1"]:
        return parts[0]
    return " / ".join(parts) or column


def summarize_abundances(path: Path, entity: str, mode: str) -> dict[str, object]:
    """Count distinct identifiers with positive abundance, as in DDA QC."""
    with path.open(encoding="utf-8", newline="") as table:
        # ProteinQuantifier puts comments before the tab-separated table.
        offset = table.tell()
        while table.readline().startswith("#"):
            offset = table.tell()
        table.seek(offset)
        frame = pd.read_csv(table, sep="\t", dtype=str, keep_default_na=False)
    columns = [column for column in frame if column.startswith("abundance|")]
    if entity not in frame or not columns:
        return {"sample_count": 0, "unique": None, "counts": {}, "coverage": []}

    identifiers = frame[entity].str.strip()
    rows = identifiers.ne("")
    quantities = frame.loc[rows, columns].apply(pd.to_numeric, errors="coerce")
    detected = (quantities.gt(0) & quantities.lt(float("inf"))).groupby(
        identifiers[rows], sort=False
    ).any()
    labels = [assay_label(column, mode) for column in columns]
    if len(set(labels)) != len(columns):
        labels = columns
    detected.columns = labels
    coverage = detected.sum(axis="columns")
    return {
        "sample_count": len(labels),
        "unique": int(coverage.gt(0).sum()),
        "counts": detected.sum().astype(int).to_dict(),
        "coverage": [int(coverage.eq(i).sum()) for i in range(1, len(labels) + 1)],
    }


def identification_counts(metrics: pd.DataFrame) -> dict[str, object]:
    """Use cohort protein groups and final per-sample or per-plex QC counts."""
    counts = metrics.loc[metrics["status"].eq("available") & metrics["group"].eq("all")]
    group_values = counts.loc[
        counts["layer"].eq("protein_inference")
        & counts["metric_name"].eq("protein_group_count")
        & counts["sample_name"].eq(""),
        "value",
    ]
    groups = pd.to_numeric(group_values, errors="coerce").dropna().unique()
    peptides = counts.loc[
        counts["layer"].eq("validated_identification")
        & counts["metric_name"].eq("distinct_peptide_count")
        & counts["sample_name"].ne("")
        & counts["fraction_id"].eq("")
    ]
    values = pd.to_numeric(peptides.set_index("sample_name")["value"], errors="coerce")
    return {
        "protein_groups": int(groups[0]) if len(groups) == 1 else None,
        "peptides_by_sample": values.dropna().astype(int).to_dict(),
    }


def collect_abundances(root: Path, dataset: str, mode: str) -> list[dict[str, object]]:
    """Summarize the final ProteinQuantifier files also supplied to DDA QC."""
    summaries = []
    for label, entity in ABUNDANCE_TABLES:
        pattern = PROTEIN_TABLE_PATTERN.format(entity).split("/", 1)[1]
        matches = sorted(path for path in (root / dataset).glob(pattern) if path.is_file())
        if len(matches) == 1:
            path = matches[0]
            summary = summarize_abundances(path, entity, mode)
            summaries.append({**summary, "file": result_link(path, root, label)})
    return summaries


def collect_ms1(root: Path, output: Path, acquisitions: list[dict[str, str]]) -> list[dict]:
    """Associate each acquisition with its optional published landscape."""
    plots = []
    for row in acquisitions:
        sample, fraction = row["sample"], row["fraction"]
        path = output / "mzML" / f"{sample}_{fraction}_MS1_landscape.html"
        if path.is_file():
            plots.append({**row, **result_link(path, root, "Open MS1 landscape")})
    return plots


def write_dashboard(inputs: argparse.Namespace) -> None:
    """Write the embedded JSON payload consumed by the dashboard renderer."""
    run = json.loads(inputs.metadata.read_text(encoding="utf-8"))
    dataset = run["dataset"]
    acquisitions = acquisition_rows(inputs.acquisitions)
    qc_output = inputs.qc / dataset / "output"
    metrics = read_table(qc_output / f"{dataset}_QC_metrics.tsv")
    totals, combined_charts = identification_summary(inputs, len(run["search_engines"]) > 1)
    roots = [*inputs.stages, inputs.protein, inputs.qc]
    files = [{"name": root.name, "files": collect_stage_files(root)} for root in roots]
    files = [group for group in files if group["files"]]
    if run["vault"]:
        files.append({"name": "ProteoVault", "files": [
            file_entry("ProteoVault database", run["vault"])
        ]})
    payload = {
        "run": run,
        "parameters_json": inputs.parameters.read_text(encoding="utf-8"),
        "acquisitions": acquisitions,
        "identifications": {**totals, **identification_counts(metrics)},
        "matrices": collect_abundances(inputs.protein, dataset, run["quantitation"]),
        "qc_charts": {**chart_data(metrics), **combined_charts},
        "ms1_plots": collect_ms1(inputs.qc, qc_output, acquisitions),
        "resources": collect_resources(roots),
        "runtime": collect_runtime(inputs.parent_trace, roots, run["vault"]),
        "files": files,
    }
    # Escape HTML delimiters before embedding JSON in a script tag.
    data = json.dumps(payload, ensure_ascii=True, allow_nan=False)
    Path("dashboard-data.json").write_text(data.replace("<", "\\u003c"), encoding="utf-8")


def main() -> None:
    """Prepare dashboard data from the staged pipeline inputs."""
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("metadata", "acquisitions", "search-ids", "filtered-ids", "acquisition-manifest",
                 "feature-manifest", "protein", "qc", "parameters"):
        parser.add_argument(f"--{name}", required=True, type=Path)
    parser.add_argument("--parent-trace", type=Path)
    parser.add_argument("--stages", nargs="*", default=[], type=Path)
    write_dashboard(parser.parse_args())


if __name__ == "__main__":
    main()
