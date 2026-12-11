// List stages in workflow order. Prefixes match output directories across releases.
const stageNames = [
  ["convert-MSData-", "Data conversion"],
  ["search-ProteomicMSMS-", "Database search"],
  ["validate-ProteomicPSM-", "PSM validation"],
  ["quantitate-ProteomicLFQ-", "LFQ peptide quantitation"],
  ["quantitate-ProteomicTMT-", "TMT peptide quantitation"],
  ["quantitate-ProteomicProtein-", "Protein quantitation"],
  ["qc-ProteomicDDA-", "Quality control"],
  ["ProteoVault", "ProteoVault"],
];

/** Resolve the display label and sort position for a stage directory. */
export function describeStage(name) {
  const index = stageNames.findIndex(([prefix]) => name.startsWith(prefix));
  return {
    title: stageNames[index]?.[1] || name,
    order: index < 0 ? stageNames.length : index,
  };
}
