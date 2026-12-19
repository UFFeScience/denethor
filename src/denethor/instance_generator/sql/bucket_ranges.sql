-- Storage price ranges (section 6). The catalog keeps sizes in GB and the price per GB.
SELECT
    bucket_range_id,
    size1_gb::numeric * 1024 * 1024 * 1024 AS size1_bytes,
    size2_gb::numeric * 1024 * 1024 * 1024 AS size2_bytes,
    cost_per_gb::double precision / (1024 * 1024 * 1024) AS cost_per_byte
FROM bucket_ranges
ORDER BY bucket_range_id
