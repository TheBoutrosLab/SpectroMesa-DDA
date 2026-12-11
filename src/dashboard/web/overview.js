import { createElement, createLink, setSelectOptions } from "./dom.js";
import { drawChart, plotGrid } from "./charts.js";
import { externalLink, externalLinks } from "./navigation.js";

const metricNumber = new Intl.NumberFormat(undefined, {maximumSignificantDigits: 5});

/** Format a summary value while keeping missing measurements distinct from zero. */
function formatMetric(value) {
  if (value === null || value === undefined || value === "") return "Unavailable";
  return typeof value === "number" ? metricNumber.format(value) : String(value);
}

/** Build a cohort summary tile with its label and optional qualifier. */
function metricTile(text, value, note) {
  const tile = createElement("div", undefined, "metric");
  tile.append(createElement("strong", formatMetric(value)), createElement("span", text));
  if (note) tile.append(createElement("small", note, "metric-note"));
  return tile;
}

/** Draw one vertical bar series for a sample metric or detection count. */
function drawColumnChart(element, names, values, units, xTitle = "") {
  const available = values.some(value => value !== null && value !== undefined);
  const trace = {
    x: names, y: values, type: "bar",
    hovertemplate: "%{x}<br>%{y:,.4~g}<extra></extra>",
  };
  return drawChart(element, available ? [trace] : [], {
    xaxis: {type: "category", automargin: true, title: xTitle},
    yaxis: {title: units, rangemode: "tozero", automargin: true, gridcolor: plotGrid},
  });
}

/** List the abundance tables and optional ProteoVault database. */
function renderPrimaryResults(matrices, files) {
  const vault = files.find(group => group.name === "ProteoVault")?.files[0];
  const primaryResults = matrices.map(({file}) => ({
    file, label: file.label + " abundance table",
  }));
  if (vault) primaryResults.push({file: vault, label: "ProteoVault database"});

  const resultsList = document.getElementById("primary-results");
  for (const {file, label} of primaryResults) {
    const row = createElement("li", undefined, "primary-result");
    const identity = createElement("div", undefined, "primary-result-identity");
    const filename = file.path.split("/").pop();
    const open = createLink(file, filename);
    open.className = "primary-result-filename";
    identity.append(createElement("strong", label), open);

    const download = createLink(file, "Download", true);
    download.className = "btn btn-sm btn-outline-primary primary-download";
    download.setAttribute("aria-label", "Download " + label);
    const icon = createElement("i", undefined, "bi bi-download");
    icon.setAttribute("aria-hidden", "true");
    download.prepend(icon);
    const controls = createElement("div", undefined, "primary-result-actions");
    if (file === vault) controls.append(externalLink(externalLinks.proteovaultR));
    controls.append(download);
    row.append(identity, controls);
    resultsList.append(row);
  }
  if (!primaryResults.length) {
    resultsList.append(createElement("li", "No primary result files available.", "text-secondary"));
  }
}

/** Show cohort counts, sample plots, and the primary result downloads. */
export function initOverview(report, samples, onSampleClick) {
  const {run, identifications, matrices, files} = report;
  const protein = matrices.find(matrix => matrix.file.label === "Protein groups");
  const peptides = matrices.find(matrix => matrix.file.label === "Peptides");
  const cohortUnit = run.quantitation === "TMT" ? "plex" : "sample";

  document.getElementById("run-summary").append(createElement("h2", run.dataset));
  const metricsList = document.getElementById("run-metrics");
  const summary = [
    [run.quantitation === "TMT" ? "TMT plexes" : "Samples", samples.length],
    ...run.search_engines.map(engine => [
      "Peptides reported by " + engine, identifications.search_peptides[engine],
    ]),
    ["Identified peptides", identifications.validated_peptides, "After PSM FDR filtering"],
    ["Quantified peptides", peptides?.unique],
    ["Inferred protein groups", identifications.protein_groups],
    ["Quantified protein groups", protein?.unique],
  ];
  for (const [text, value, note] of summary) {
    metricsList.append(metricTile(text, value, note));
  }

  // Identification counts are per sample or plex. Quantitation counts are per abundance column.
  const identified = identifications.peptides_by_sample;
  const metrics = [
    ...(Object.keys(identified).length ? [["Validated peptides by " + cohortUnit, identified, cohortUnit]] : []),
    ...matrices.filter(matrix => matrix.sample_count)
      .map(matrix => ["Quantified " + matrix.file.label.toLowerCase() + " by assay", matrix.counts, "assay"]),
  ];
  const metricSelect = document.getElementById("overview-metric");
  const sampleCounts = document.getElementById("sample-counts");
  setSelectOptions(metricSelect, metrics.map(([text], index) => [index, text]));

  /** Redraw counts using the selected metric's sample, plex, or assay labels. */
  function updateSampleCounts() {
    const [text, counts, unit] = metrics[Number(metricSelect.value)] || ["Entities", {}, ""];
    const labels = unit === "assay" ? Object.keys(counts) : samples;
    const chart = drawColumnChart(sampleCounts, labels, labels.map(label => counts[label]), text);
    if (unit === cohortUnit) {
      chart?.then(plot => plot.on("plotly_click", event => onSampleClick(event.points[0].x)));
    }
  }
  metricSelect.onchange = updateSampleCounts;
  updateSampleCounts();

  // Prefer protein groups for detection coverage, with another mapped matrix as a fallback.
  const coverageMatrix = protein?.sample_count
    ? protein : matrices.find(matrix => matrix.sample_count);
  const coverage = coverageMatrix?.coverage || [];
  drawColumnChart(
    document.getElementById("detection"),
    coverage.map((_, index) => String(index + 1)),
    coverage,
    coverageMatrix?.file.label || "Entities",
    "Assays with positive abundance",
  );
  document.getElementById("coverage-caption").textContent = coverageMatrix
    ? coverageMatrix.file.label + " · " + coverageMatrix.sample_count + " abundance columns"
    : "No abundance columns available.";
  renderPrimaryResults(matrices, files);
}
