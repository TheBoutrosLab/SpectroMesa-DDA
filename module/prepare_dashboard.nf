process prepare_dashboard {
    container params.docker_image_dashboard_python

    input:
        path 'input-acquisitions.csv'
        path parameterSnapshot
        path parentTrace
        path searchIds
        path filteredIds
        tuple path(acquisitionManifest), path(featureManifest)
        path proteinDir
        path qcDir
        path stageDirs
        val vaultName
        path dashboardSource

    output:
        path 'dashboard-data.json', emit: data

    script:
        def metadata = groovy.json.JsonOutput.toJson([
            dataset: params.dataset_id,
            version: workflow.manifest.version,
            quantitation: params.experiment_type,
            search_engines: params.search_ProteomicMSMS.search_engines,
            grouping: params.quantitate_ProteomicProtein.protein_grouping_algorithm,
            vault: vaultName
        ])
        def stages = stageDirs.collect { "'${it}'" }.join(' ')
        """
        set -euo pipefail
        cat > run-metadata.json <<'DASHBOARD_METADATA'
        ${metadata}
        DASHBOARD_METADATA
        python '${dashboardSource}/PrepareDashboard.py' \\
            --metadata run-metadata.json \\
            --acquisitions input-acquisitions.csv \\
            --parameters '${parameterSnapshot}' \\
            --parent-trace '${parentTrace}' \\
            --search-ids '${searchIds}' \\
            --filtered-ids '${filteredIds}' \\
            --acquisition-manifest '${acquisitionManifest}' \\
            --feature-manifest '${featureManifest}' \\
            --protein '${proteinDir}' \\
            --qc '${qcDir}' \\
            --stages ${stages}
        """
}
