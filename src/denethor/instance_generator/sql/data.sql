-- Data of the instance (section 3): the files read and written by the function executions.
-- Sizes in bytes, average read and write times in seconds. A file that no activation produces is static
-- (an input of the workflow); the others are dynamic.
-- The size is the one of the copy the functions read: for the files in file_original_values, file.file_size
-- holds the size of another copy. The averages add the values in the order they were recorded, so the
-- result does not depend on the query plan.
WITH file_read AS (
    SELECT f.file_id, COALESCE(o.file_size, f.file_size) AS file_size
    FROM file f
    LEFT JOIN file_original_values o ON o.file_id = f.file_id
),
produced AS (
    SELECT
        ef.file_id,
        CAST(avg(f.file_size) AS INTEGER) AS file_size,
        avg(ef.transfer_duration ORDER BY ef.ef_id) * 0.001 AS write_time_avg
    FROM execution_file ef
    JOIN file_read f ON f.file_id = ef.file_id
    JOIN service_execution se ON se.se_id = ef.se_id
    WHERE ef.transfer_type = 'produced' AND se.we_id = ANY(:we_ids_fx)
    GROUP BY ef.file_id
),
consumed AS (
    SELECT
        ef.file_id,
        CAST(avg(f.file_size) AS INTEGER) AS file_size,
        avg(ef.transfer_duration ORDER BY ef.ef_id) * 0.001 AS read_time_avg
    FROM execution_file ef
    JOIN file_read f ON f.file_id = ef.file_id
    JOIN service_execution se ON se.se_id = ef.se_id
    WHERE ef.transfer_type = 'consumed' AND se.we_id = ANY(:we_ids_fx)
    GROUP BY ef.file_id
)
SELECT
    COALESCE(c.file_id, p.file_id) AS data_id,
    COALESCE(c.file_size, p.file_size) AS data_size_bytes,
    c.read_time_avg,
    p.write_time_avg,
    p.file_id IS NULL AS is_static
FROM consumed c
FULL OUTER JOIN produced p ON p.file_id = c.file_id
ORDER BY c.file_id NULLS LAST, p.file_id
