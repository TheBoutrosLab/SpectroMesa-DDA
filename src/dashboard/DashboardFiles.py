"""Link to the published analytical outputs of each SpectroMesa-DDA stage."""

from pathlib import Path
from typing import TypedDict
from urllib.parse import quote


ABUNDANCE_TABLES = (
    ("Protein groups", "protein"),
    ("Peptides", "peptide"),
)
PROTEIN_TABLE_PATTERN = "*/OpenMS-*/output/*_ProteinQuantifier_{}.csv"

# Restrict the browser to deliverables under each child's published output paths.
STAGE_OUTPUTS = {
    "convert-MSData-": (
        ("*/*/output/*.mzML", "Converted mzML"),
    ),
    "search-ProteomicMSMS-": (
        ("*/OpenMS-*/output/*.idXML", "Sample search identifications"),
        ("*/OpenMS-*/output/per_fraction/*/*.idXML", "Fraction search identifications"),
        ("*/OpenMS-*/output/per_fraction/MSFragger/*.pepXML", "MSFragger fraction search results"),
        ("*/OpenMS-*/output/*.mzTab", "Search identifications (mzTab)"),
        ("*/OpenMS-*/output/reindex_mzml/*.mzML", "Reindexed mzML"),
    ),
    "validate-ProteomicPSM-": (
        ("*/OpenMS-*/output/*_filter.idXML", "Filtered identifications"),
        ("*/OpenMS-*/output/*_filter.mzTab", "Filtered identifications (mzTab)"),
        ("*/OpenMS-*/output/*_idswitch_pep.idXML", "Unfiltered PEP-scored identifications"),
        ("*/ProtLoom-*/output/*_filter.idXML", "ProtLoom filtered identifications"),
        ("*/ProtLoom-*/output/*_groups.tsv", "ProtLoom protein groups"),
    ),
    "quantitate-ProteomicLFQ-": (
        ("OpenMS-*/output/**/*_IDConflictResolver.consensusXML", "Resolved LFQ features"),
    ),
    "quantitate-ProteomicTMT-": (
        ("OpenMS-*/output/**/*_IDConflictResolver.consensusXML", "Resolved TMT features"),
        ("OpenMS-*/output/**/*_ProteinQuantifier_peptide.csv", "TMT peptide quantities"),
        ("OpenMS-*/output/**/*_LinkedFeatures.tsv", "Linked TMT features"),
        ("OpenMS-*/output/**/*_MADNormalizer_scaling.tsv", "TMT normalization factors"),
    ),
    "quantitate-ProteomicProtein-": (
        *((PROTEIN_TABLE_PATTERN.format(entity), label + " abundance table")
          for label, entity in ABUNDANCE_TABLES),
        ("*/**/output/*_ProteinProphet.protXML", "ProteinProphet grouping result"),
        ("*/**/output/*_ProteinProphet_filtered.idXML", "Filtered ProteinProphet groups"),
        ("*/**/output/*_IDConflictResolver.consensusXML", "ProteinInferencer groups and features"),
    ),
    "qc-ProteomicDDA-": (
        ("*/output/*_QC_metrics.tsv", "Consolidated QC metrics"),
        ("*/output/mzML/*_MS1_landscape.html", "MS1 landscape"),
        ("*/output/mzML/*_MS1_matrix.tsv", "MS1 landscape data"),
        ("*/output/mzML/*_MS1_matrix.json", "MS1 landscape metadata"),
        ("*/output/mzML/*_metrics.tsv", "Acquisition metrics"),
        ("*/output/search_idXML/*_metrics.tsv", "Search metrics"),
        ("*/output/filtered_idXML/*_metrics.tsv", "Validated identification metrics"),
        ("*/output/PSMFeatures/*_metrics.tsv", "PSM feature metrics"),
        ("*/output/ProteinGroups/*_metrics.tsv", "Protein inference metrics"),
        ("*/output/ProteinQuantifier/*_metrics.tsv", "Abundance metrics"),
    ),
}


class ReportFile(TypedDict):
    """Describe a published file and its link relative to the dashboard."""

    label: str
    path: str
    url: str
    bytes: int | None


def file_entry(label: str, location: Path | str, size: int | None = None) -> ReportFile:
    """Store the displayed path separately from its escaped relative link."""
    return {"label": label, "path": str(location), "url": quote(str(location)), "bytes": size}


def result_link(path: Path, root: Path, label: str) -> ReportFile:
    """Map a staged child pipeline file to its published path."""
    location = Path("main_workflow") / root.name / path.relative_to(root)
    return file_entry(label, location, path.stat().st_size)


def staged_result_path(source: str, stage: Path) -> Path:
    """Resolve a manifest path inside its staged child results directory."""
    path = Path(source)
    for parent in path.parents:
        if parent.name == stage.name:
            return stage / path.relative_to(parent)
    raise ValueError(f"Expected {source} inside a {stage.name} output directory")


def collect_stage_files(root: Path) -> list[ReportFile]:
    """List the final outputs published by one child pipeline."""
    for prefix, patterns in STAGE_OUTPUTS.items():
        if root.name.startswith(prefix):
            return [
                result_link(path, root, label)
                for pattern, label in patterns
                for path in sorted(root.glob(pattern))
                if path.is_file()
            ]
    return []
