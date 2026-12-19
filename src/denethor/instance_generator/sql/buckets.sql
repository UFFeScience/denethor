-- Storage devices (buckets) that hold the files of the executions (section 1).
SELECT DISTINCT fi.file_bucket
FROM service_execution se
JOIN execution_file ef ON ef.se_id = se.se_id
JOIN file fi ON fi.file_id = ef.file_id
WHERE se.we_id = ANY(:we_ids)
ORDER BY fi.file_bucket
