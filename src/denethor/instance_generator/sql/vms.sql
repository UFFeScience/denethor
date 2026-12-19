-- VM types offered to the scheduler (section 4). Storage is kept in MB in the catalog.
SELECT
    vm_id,
    cpu_slowdown,
    cost AS cost_per_second,
    storage::bigint * 1024 * 1024 AS storage_bytes,
    bandwidth AS bandwidth_mbps
FROM vm_configurations
ORDER BY vm_id
