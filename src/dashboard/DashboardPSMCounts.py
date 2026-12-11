"""Count unique raw PSM assignments across the selected DDA search engines."""

import csv
import math
import re
from collections import Counter, defaultdict
from xml.etree.ElementTree import iterparse

from DashboardFiles import staged_result_path


MODIFICATION = re.compile(r"\([^()]*\)|\[[^\[\]]*\]")
THERMO_SCAN = re.compile(r"(?:controllerType=0 controllerNumber=1 )?scan=(\d+)")
PIN_SPECTRUM = re.compile(r"run_\d+\.(\d+)\.\d+\.([1-9]\d*)_\d+")
PIN_FLANKS = re.compile(r"[A-Z-]\.(.+)\.[A-Z-]")


def unmodified(sequence):
    """Remove OpenMS modification annotations for cohort sequence totals."""
    while (stripped := MODIFICATION.sub("", sequence)) != sequence:
        sequence = stripped
    return sequence.strip(".")


def idxml_identifications(path):
    """Stream each peptide identification with the spectrum files from its run."""
    parents = []
    spectrum_files = []
    for event, element in iterparse(path, events=("start", "end")):
        if event == "start":
            if element.tag == "IdentificationRun":
                spectrum_files = []
            parents.append(element)
            continue
        if element.tag == "UserParam" and element.get("name") == "spectra_data":
            spectrum_files = element.get("value", "").strip("[]").split(",")
        if element.tag == "PeptideIdentification":
            yield element, spectrum_files
        parents.pop()
        if parents and parents[-1].tag != "PeptideIdentification":
            parents[-1].remove(element)


def basename(value):
    """Match an mzML filename to OpenMS metadata that may omit its extension."""
    name = value.strip().replace("\\", "/").rsplit("/", 1)[-1].lower()
    return name.removesuffix(".mzml")


def acquisition_name(identification, spectrum_files, acquisitions):
    """Resolve a merged idXML identification to its acquisition in the manifest."""
    metadata = {entry.get("name"): entry.get("value", "")
                for entry in identification.findall("UserParam")}
    sources = []
    index = metadata.get("id_merge_index", "")
    if index.isdecimal() and int(index) < len(spectrum_files):
        sources.append(spectrum_files[int(index)])
    sources.extend(metadata.get(key, "") for key in ("base_name", "file_origin"))
    if len(spectrum_files) == 1:
        sources.append(spectrum_files[0])
    return next((name for source in sources if (name := basename(source)) in acquisitions),
                next(iter(acquisitions)) if len(acquisitions) == 1 else "")


def integer(value):
    """Return an integer recorded in an idXML or PIN field, when present."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if math.isfinite(number) and number.is_integer() else None


def top_charge_hit(identification, hits, spectrum_files, acquisitions):
    """Select the raw hit using the engine's own score direction."""
    ranked = []
    for hit in hits:
        try:
            score = float(hit.get("score", "nan"))
        except ValueError:
            continue
        if math.isfinite(score):
            ranked.append((score, hit))
    if not ranked:
        return None
    best = max if identification.get("higher_score_better") in ("true", "1") else min
    hit = best(ranked, key=lambda item: item[0])[1]
    charge = integer(hit.get("charge"))
    if charge is None or charge < 1:
        return None

    spectrum = " ".join(identification.get("spectrum_reference", "").split())
    if scan := THERMO_SCAN.fullmatch(spectrum):
        spectrum = f"scan={int(scan[1])}"
    acquisition = acquisition_name(identification, spectrum_files, acquisitions)
    sequence = hit.get("sequence", "")
    # Without complete identity, keep the observation separate.
    key = (acquisition, spectrum, sequence, charge) if all(
        (acquisition, spectrum, sequence)
    ) else object()
    return key, charge


def collect_search_file(path, peptides, charge_hits, acquisitions):
    """Collect peptide sequences and, when requested, keyed top hits from one search."""
    for identification, spectrum_files in idxml_identifications(path):
        hits = identification.findall("PeptideHit")
        peptides.update(filter(None, (unmodified(hit.get("sequence", "")) for hit in hits)))
        if charge_hits is not None:
            top = top_charge_hit(identification, hits, spectrum_files, acquisitions)
            if top is not None:
                key, charge = top
                charge_hits[key] = charge


def search_counts(search_rows, search_root, acquisition_rows, combined):
    """Read raw hits once for the Overview and the combined charge chart."""
    acquisitions = defaultdict(set)
    for row in acquisition_rows.itertuples(index=False):
        acquisitions[row.sample_name].add(basename(row.path))
    sequences = defaultdict(set)
    charges = {}
    for sample, rows in search_rows.groupby("sample_name", sort=False):
        charge_hits = {} if combined else None
        for row in rows.itertuples(index=False):
            collect_search_file(
                staged_result_path(row.idXML, search_root), sequences[row.search_engine],
                charge_hits, acquisitions[sample],
            )
        if charge_hits:
            charges[(sample, "")] = Counter(charge_hits.values())
    return {engine: len(peptides) for engine, peptides in sequences.items()}, charges


def pin_assignments(path):
    """Read assignments and enzyme annotations from one edited MSBooster PIN."""
    with path.open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            before, after = integer(row.get("enzN")), integer(row.get("enzC"))
            specificity = (before + after if before in (0, 1) and after in (0, 1) else None)
            missed = integer(row.get("enzInt"))
            peptide = row.get("Peptide", "").strip()
            if flanks := PIN_FLANKS.fullmatch(peptide):
                peptide = flanks[1]
            scan_charge = PIN_SPECTRUM.fullmatch(row.get("SpecId", ""))
            key = (scan_charge[1], peptide, scan_charge[2]) if scan_charge and peptide else object()
            yield key, specificity, min(missed, 2) if missed is not None and missed >= 0 else None


def count_enzyme_categories(paths):
    """Count each undisputed enzyme category once per PSM in an acquisition."""
    specificity_sets, missed_sets = defaultdict(set), defaultdict(set)
    for path in paths:
        for key, specificity, missed in pin_assignments(path):
            if specificity is not None:
                specificity_sets[key].add(specificity)
            if missed is not None:
                missed_sets[key].add(missed)
    return tuple(
        Counter(next(iter(values)) for values in categories.values() if len(values) == 1)
        for categories in (specificity_sets, missed_sets)
    )


def cleavage_counts(feature_rows, validation_root):
    """Combine enzyme observations per acquisition without repeating a PSM."""
    specificity_by_run, missed_by_run = {}, {}
    msbooster = feature_rows.loc[feature_rows["route"].eq("MSBooster")]
    for acquisition, rows in msbooster.groupby(["sample_name", "fraction_id"], sort=False):
        specificity, missed = count_enzyme_categories(
            staged_result_path(source, validation_root) for source in rows["path"]
        )
        if specificity:
            specificity_by_run[acquisition] = specificity
        if missed:
            missed_by_run[acquisition] = missed
    return specificity_by_run, missed_by_run


def count_chart(counts, categories, unit):
    """Make one series per category from counts keyed by sample and fraction."""
    return {"type": "bar", "unit": unit, "series": [
        {"name": label, "points": [
            {"sample": sample, "fraction": fraction, "value": values[category]}
            for (sample, fraction), values in counts.items()
        ]}
        for category, label in categories
    ]}
