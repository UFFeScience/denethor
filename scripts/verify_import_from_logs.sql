-- Compares a database imported from the archived logs (schema public) with the dump of 2025-06-29 (schema dump,
-- copied by scripts/verify_import_from_logs.sh), by natural key:
--
--   workflow execution   execution_tag
--   activation           request_id (with its execution, activity, provider and memory size compared as columns)
--   transfer             request_id + file name, bucket and path + transfer type
--   statistic            request_id + statistic name
--   file                 name, bucket and path (the hash: against the manifest database/file_hashes.csv, by name
--                        and path, because the dump has no hash)
--   configuration        provider + memory size (timeout, vCPU and storage are not compared)
--
-- Numbers are compared with a relative tolerance of 1e-9; everything else must be equal. Two differences are
-- documented and expected (database/adjustments/README.md):
--
--   (1) the dump has 642,400 duplicated rows of execution_file (adjustment 01 removes them);
--   (2) in the Lambda activations of maf_database_creator of groups 1 to 3 (we_id 68 to 267 in the dump), the dump
--       holds the estimated input transfer (database/maintenance/update_ef_transfer_duration.sql): duration,
--       billed_duration, consumed_files_transfer_duration and the consumed transfers differ from the logs, which
--       recorded the measured value; the dump keeps the measured values in service_execution.original_values.
--       In the logs, the duration of each of those consumed transfers is exactly 0, so a transfer counts as
--       difference (2) only when its imported duration is 0.
--
-- The result is the table verify.checks; scripts/verify_import_from_logs.sh fails when a check has a found value
-- other than the expected one.

\set ON_ERROR_STOP 1
\pset pager off
\pset footer off
SET client_min_messages = warning;
SET timezone = 'UTC';

DROP SCHEMA IF EXISTS verify CASCADE;
CREATE SCHEMA verify;

CREATE FUNCTION verify.differ(a double precision, b double precision) RETURNS boolean
LANGUAGE sql IMMUTABLE AS
$$ SELECT (a IS NULL) <> (b IS NULL) OR abs(a - b) > 1e-9 * greatest(1, abs(a), abs(b)) $$;

CREATE TABLE verify.checks (
    no          integer PRIMARY KEY,
    area        text NOT NULL,
    description text NOT NULL,
    expected    bigint NOT NULL,
    found       bigint
);

-- ---- workflow executions ---------------------------------------------------------------------------------------
CREATE TABLE verify.executions AS
SELECT i.execution_tag, i.we_id AS import_we_id, d.we_id AS dump_we_id,
       CASE WHEN d.we_id BETWEEN 68 AND 134 THEN 1 WHEN d.we_id BETWEEN 135 AND 200 THEN 2
            WHEN d.we_id BETWEEN 201 AND 267 THEN 3 WHEN d.we_id BETWEEN 269 AND 302 THEN 4 END AS grp,
       (SELECT min(p.provider_tag) FROM service_execution s
          JOIN provider_configuration c ON c.conf_id = s.provider_conf_id JOIN provider p USING (provider_id)
         WHERE s.we_id = i.we_id) AS provider_tag,
       (i.start_time IS DISTINCT FROM d.start_time) AS diff_start_time,
       (i.end_time IS DISTINCT FROM d.end_time) AS diff_end_time,
       verify.differ(i.duration, d.duration) AS diff_duration,
       (i.input_count IS DISTINCT FROM d.input_count) AS diff_input_count,
       (i.input_list IS DISTINCT FROM d.input_list) AS diff_input_list,
       (i.runtime_data IS DISTINCT FROM d.runtime_data) AS diff_runtime_data,
       (i.info IS DISTINCT FROM d.info) AS diff_info
FROM public.workflow_execution i LEFT JOIN dump.workflow_execution d USING (execution_tag);

INSERT INTO verify.checks VALUES
 (1, 'workflow_execution', 'executions imported', 228, (SELECT count(*) FROM verify.executions)),
 (2, 'workflow_execution', 'executions imported, AWS Lambda', 190,
     (SELECT count(*) FROM verify.executions WHERE provider_tag = 'aws_lambda')),
 (3, 'workflow_execution', 'executions imported, AWS EC2', 38,
     (SELECT count(*) FROM verify.executions WHERE provider_tag = 'aws_ec2')),
 (4, 'workflow_execution', 'imported executions without a pair in the dump (or outside groups 1-4)', 0,
     (SELECT count(*) FROM verify.executions WHERE dump_we_id IS NULL OR grp IS NULL)),
 (5, 'workflow_execution', 'executions of groups 1-4 in the dump (we_id >= 68, with activations) not imported', 0,
     (SELECT count(*) FROM dump.workflow_execution d
       WHERE d.we_id >= 68 AND EXISTS (SELECT 1 FROM dump.service_execution s WHERE s.we_id = d.we_id)
         AND NOT EXISTS (SELECT 1 FROM verify.executions e WHERE e.dump_we_id = d.we_id))),
 (6, 'workflow_execution', 'paired executions with a different column (times, duration, inputs, runtime data, info)', 0,
     (SELECT count(*) FROM verify.executions WHERE dump_we_id IS NOT NULL AND (diff_start_time OR diff_end_time
         OR diff_duration OR diff_input_count OR diff_input_list OR diff_runtime_data OR diff_info)));

-- ---- activations -----------------------------------------------------------------------------------------------
CREATE TABLE verify.import_se AS
SELECT w.execution_tag, p.provider_tag, a.activity_name, c.memory_mb, s.*
FROM public.service_execution s JOIN public.workflow_execution w USING (we_id)
     JOIN public.workflow_activity a USING (activity_id)
     JOIN public.provider_configuration c ON c.conf_id = s.provider_conf_id JOIN public.provider p USING (provider_id);

CREATE TABLE verify.dump_se AS
SELECT w.execution_tag, e.grp, p.provider_tag, a.activity_name, c.memory_mb, s.*, s.original_values::jsonb AS measured
FROM dump.service_execution s JOIN dump.workflow_execution w USING (we_id)
     JOIN verify.executions e ON e.dump_we_id = s.we_id
     JOIN dump.workflow_activity a USING (activity_id)
     JOIN dump.provider_configuration c ON c.conf_id = s.provider_conf_id JOIN dump.provider p USING (provider_id);

CREATE INDEX ON verify.import_se (request_id);
CREATE INDEX ON verify.dump_se (request_id);
ANALYZE verify.import_se;
ANALYZE verify.dump_se;

-- Columns that differ, against the dump as recorded (diff_recorded) and against the measured values that the dump
-- keeps in original_values, where it has them (diff_measured).
CREATE TABLE verify.se_cmp AS
SELECT d.grp, i.provider_tag, i.activity_name, i.request_id, d.measured IS NOT NULL AS has_measured,
       array_remove(ARRAY[
         CASE WHEN i.execution_tag IS DISTINCT FROM d.execution_tag THEN 'execution' END,
         CASE WHEN i.activity_name IS DISTINCT FROM d.activity_name THEN 'activity' END,
         CASE WHEN i.provider_tag IS DISTINCT FROM d.provider_tag OR i.memory_mb IS DISTINCT FROM d.memory_mb
              THEN 'configuration' END,
         CASE WHEN i.log_stream_name IS DISTINCT FROM d.log_stream_name THEN 'log_stream_name' END,
         CASE WHEN i.start_time IS DISTINCT FROM d.start_time THEN 'start_time' END,
         CASE WHEN i.end_time IS DISTINCT FROM d.end_time THEN 'end_time' END,
         CASE WHEN verify.differ(i.duration, d.duration) THEN 'duration' END,
         CASE WHEN verify.differ(i.billed_duration, d.billed_duration) THEN 'billed_duration' END,
         CASE WHEN verify.differ(i.init_duration, d.init_duration) THEN 'init_duration' END,
         CASE WHEN i.memory_size IS DISTINCT FROM d.memory_size THEN 'memory_size' END,
         CASE WHEN i.max_memory_used IS DISTINCT FROM d.max_memory_used THEN 'max_memory_used' END,
         CASE WHEN i.consumed_files_count IS DISTINCT FROM d.consumed_files_count THEN 'consumed_files_count' END,
         CASE WHEN i.consumed_files_size IS DISTINCT FROM d.consumed_files_size THEN 'consumed_files_size' END,
         CASE WHEN verify.differ(i.consumed_files_transfer_duration, d.consumed_files_transfer_duration)
              THEN 'consumed_files_transfer_duration' END,
         CASE WHEN i.produced_files_count IS DISTINCT FROM d.produced_files_count THEN 'produced_files_count' END,
         CASE WHEN i.produced_files_size IS DISTINCT FROM d.produced_files_size THEN 'produced_files_size' END,
         CASE WHEN verify.differ(i.produced_files_transfer_duration, d.produced_files_transfer_duration)
              THEN 'produced_files_transfer_duration' END,
         CASE WHEN i.error_message IS DISTINCT FROM d.error_message THEN 'error_message' END
       ], NULL) AS diff_recorded,
       CASE WHEN d.measured IS NULL THEN '{}'::text[] ELSE array_remove(ARRAY[
         CASE WHEN d.measured ? 'start_time' AND i.start_time IS DISTINCT FROM (d.measured->>'start_time')::timestamptz
              THEN 'start_time' END,
         CASE WHEN d.measured ? 'end_time' AND i.end_time IS DISTINCT FROM (d.measured->>'end_time')::timestamptz
              THEN 'end_time' END,
         CASE WHEN d.measured ? 'duration' AND verify.differ(i.duration, (d.measured->>'duration')::float8)
              THEN 'duration' END,
         CASE WHEN d.measured ? 'billed_duration'
                   AND verify.differ(i.billed_duration, (d.measured->>'billed_duration')::float8)
              THEN 'billed_duration' END,
         CASE WHEN d.measured ? 'init_duration'
                   AND verify.differ(i.init_duration, (d.measured->>'init_duration')::float8)
              THEN 'init_duration' END,
         CASE WHEN d.measured ? 'memory_size' AND i.memory_size IS DISTINCT FROM (d.measured->>'memory_size')::int
              THEN 'memory_size' END,
         CASE WHEN d.measured ? 'max_memory_used'
                   AND i.max_memory_used IS DISTINCT FROM (d.measured->>'max_memory_used')::int
              THEN 'max_memory_used' END,
         CASE WHEN d.measured ? 'consumed_files_count'
                   AND i.consumed_files_count IS DISTINCT FROM (d.measured->>'consumed_files_count')::int
              THEN 'consumed_files_count' END,
         CASE WHEN d.measured ? 'consumed_files_size'
                   AND i.consumed_files_size IS DISTINCT FROM (d.measured->>'consumed_files_size')::int
              THEN 'consumed_files_size' END,
         CASE WHEN d.measured ? 'consumed_files_transfer_duration'
                   AND verify.differ(i.consumed_files_transfer_duration,
                                     (d.measured->>'consumed_files_transfer_duration')::float8)
              THEN 'consumed_files_transfer_duration' END,
         CASE WHEN d.measured ? 'produced_files_count'
                   AND i.produced_files_count IS DISTINCT FROM (d.measured->>'produced_files_count')::int
              THEN 'produced_files_count' END,
         CASE WHEN d.measured ? 'produced_files_size'
                   AND i.produced_files_size IS DISTINCT FROM (d.measured->>'produced_files_size')::int
              THEN 'produced_files_size' END,
         CASE WHEN d.measured ? 'produced_files_transfer_duration'
                   AND verify.differ(i.produced_files_transfer_duration,
                                     (d.measured->>'produced_files_transfer_duration')::float8)
              THEN 'produced_files_transfer_duration' END
       ], NULL) END AS diff_measured
FROM verify.import_se i JOIN verify.dump_se d USING (request_id);

-- Difference (2): the estimated input transfer of maf_database_creator on Lambda, groups 1 to 3
ALTER TABLE verify.se_cmp ADD COLUMN documented boolean;
UPDATE verify.se_cmp SET documented =
       provider_tag = 'aws_lambda' AND activity_name = 'maf_database_creator' AND grp BETWEEN 1 AND 3
       AND has_measured AND cardinality(diff_recorded) > 0 AND cardinality(diff_measured) = 0
       AND diff_recorded <@ ARRAY['duration', 'billed_duration', 'consumed_files_transfer_duration'];
CREATE INDEX ON verify.se_cmp (request_id);
ANALYZE verify.se_cmp;

INSERT INTO verify.checks VALUES
 (10, 'service_execution', 'activations imported', 22386, (SELECT count(*) FROM verify.import_se)),
 (11, 'service_execution', 'activations imported, AWS Lambda', 18655,
      (SELECT count(*) FROM verify.import_se WHERE provider_tag = 'aws_lambda')),
 (12, 'service_execution', 'activations imported, AWS EC2', 3731,
      (SELECT count(*) FROM verify.import_se WHERE provider_tag = 'aws_ec2')),
 (13, 'service_execution', 'activations of the paired executions in the dump', 22386,
      (SELECT count(*) FROM verify.dump_se)),
 (14, 'service_execution', 'request_id repeated in the import', 0,
      (SELECT count(*) FROM (SELECT request_id FROM verify.import_se GROUP BY 1 HAVING count(*) > 1) q)),
 (15, 'service_execution', 'request_id repeated in the dump', 0,
      (SELECT count(*) FROM (SELECT request_id FROM verify.dump_se GROUP BY 1 HAVING count(*) > 1) q)),
 (16, 'service_execution', 'activations only in the import', 0,
      (SELECT count(*) FROM verify.import_se i WHERE NOT EXISTS (SELECT 1 FROM verify.dump_se d
                                                              WHERE d.request_id = i.request_id))),
 (17, 'service_execution', 'activations only in the dump', 0,
      (SELECT count(*) FROM verify.dump_se d WHERE NOT EXISTS (SELECT 1 FROM verify.import_se i
                                                            WHERE i.request_id = d.request_id))),
 (18, 'service_execution', 'activations different from the dump, other than difference (2)', 0,
      (SELECT count(*) FROM verify.se_cmp WHERE cardinality(diff_recorded) > 0 AND NOT documented)),
 (19, 'service_execution', 'difference (2): maf_database_creator activations, Lambda, groups 1-3, estimated in the dump', 4155,
      (SELECT count(*) FROM verify.se_cmp WHERE documented)),
 (20, 'service_execution', 'activations with measured values in the dump (original_values) that differ from them', 0,
      (SELECT count(*) FROM verify.se_cmp WHERE cardinality(diff_measured) > 0));

-- ---- transfers -------------------------------------------------------------------------------------------------
CREATE TABLE verify.import_ef AS
SELECT s.request_id, f.file_name, f.file_bucket, f.file_path, e.transfer_type, count(*) AS n,
       min(e.transfer_duration) AS td, max(e.transfer_duration) AS td_max, min(f.file_size) AS file_size
FROM public.execution_file e JOIN public.service_execution s USING (se_id) JOIN public.file f USING (file_id)
GROUP BY 1, 2, 3, 4, 5;

CREATE TABLE verify.dump_ef AS
SELECT s.request_id, f.file_name, f.file_bucket, f.file_path, e.transfer_type, count(*) AS n,
       min(e.transfer_duration) AS td, max(e.transfer_duration) AS td_max, min(f.file_size) AS file_size,
       count(DISTINCT e.file_id) AS file_rows
FROM dump.execution_file e JOIN dump.service_execution s USING (se_id) JOIN dump.file f USING (file_id)
WHERE s.we_id IN (SELECT dump_we_id FROM verify.executions)
GROUP BY 1, 2, 3, 4, 5;

CREATE TABLE verify.ef_cmp AS
SELECT coalesce(i.request_id, d.request_id) AS request_id, coalesce(i.transfer_type, d.transfer_type) AS transfer_type,
       i.request_id IS NULL AS only_dump, d.request_id IS NULL AS only_import,
       verify.differ(i.td, d.td) AS diff_duration, verify.differ(i.file_size, d.file_size) AS diff_size,
       i.td AS import_duration
FROM verify.import_ef i FULL JOIN verify.dump_ef d USING (request_id, file_name, file_bucket, file_path, transfer_type);
ALTER TABLE verify.ef_cmp ADD COLUMN documented boolean;
UPDATE verify.ef_cmp c SET documented = c.transfer_type = 'consumed' AND c.diff_duration AND NOT c.diff_size
       AND c.import_duration = 0
       AND EXISTS (SELECT 1 FROM verify.se_cmp s WHERE s.request_id = c.request_id AND s.documented);

INSERT INTO verify.checks VALUES
 (30, 'execution_file', 'transfer keys in the import', 1782054, (SELECT count(*) FROM verify.import_ef)),
 (31, 'execution_file', 'transfer keys in the dump', 1782054, (SELECT count(*) FROM verify.dump_ef)),
 (32, 'execution_file', 'transfer keys repeated in the import', 0, (SELECT count(*) FROM verify.import_ef WHERE n > 1)),
 (33, 'execution_file', 'difference (1): duplicated rows in the dump', 642400,
      (SELECT coalesce(sum(n - 1), 0) FROM verify.dump_ef WHERE n > 1)),
 (34, 'execution_file', 'duplicated rows in the dump that are not identical copies', 0,
      (SELECT count(*) FROM verify.dump_ef WHERE n > 1 AND (td IS DISTINCT FROM td_max OR file_rows > 1))),
 (35, 'execution_file', 'transfer keys only in the import', 0, (SELECT count(*) FROM verify.ef_cmp WHERE only_import)),
 (36, 'execution_file', 'transfer keys only in the dump', 0, (SELECT count(*) FROM verify.ef_cmp WHERE only_dump)),
 (37, 'execution_file', 'transfers different from the dump, other than difference (2)', 0,
      (SELECT count(*) FROM verify.ef_cmp WHERE NOT only_import AND NOT only_dump
                                             AND (diff_duration OR diff_size) AND NOT documented)),
 (38, 'execution_file', 'difference (2): consumed transfers of those activations, 0 in the logs and estimated in the dump', 645820,
      (SELECT count(*) FROM verify.ef_cmp WHERE documented));

-- ---- statistics ------------------------------------------------------------------------------------------------
CREATE TABLE verify.import_es AS
SELECT s.request_id, st.statistics_name, count(*) AS n, min(e.value_float) AS vf, min(e.value_integer) AS vi,
       min(e.value_string) AS vs
FROM public.execution_statistics e JOIN public.statistics st USING (statistics_id)
     JOIN public.service_execution s USING (se_id)
GROUP BY 1, 2;

CREATE TABLE verify.dump_es AS
SELECT s.request_id, st.statistics_name, count(*) AS n, min(e.value_float) AS vf, min(e.value_integer) AS vi,
       min(e.value_string) AS vs
FROM dump.execution_statistics e JOIN dump.statistics st USING (statistics_id)
     JOIN dump.service_execution s USING (se_id)
WHERE s.we_id IN (SELECT dump_we_id FROM verify.executions)
GROUP BY 1, 2;

INSERT INTO verify.checks VALUES
 (40, 'execution_statistics', 'statistics rows in the import', 30228, (SELECT coalesce(sum(n), 0) FROM verify.import_es)),
 (41, 'execution_statistics', 'statistics rows in the dump', 30228, (SELECT coalesce(sum(n), 0) FROM verify.dump_es)),
 (42, 'execution_statistics', 'statistics keys repeated (import or dump)', 0,
      (SELECT (SELECT count(*) FROM verify.import_es WHERE n > 1) + (SELECT count(*) FROM verify.dump_es WHERE n > 1))),
 (43, 'execution_statistics', 'statistics only on one side', 0,
      (SELECT count(*) FROM verify.import_es i FULL JOIN verify.dump_es d USING (request_id, statistics_name)
        WHERE i.request_id IS NULL OR d.request_id IS NULL)),
 (44, 'execution_statistics', 'statistics with a different value', 0,
      (SELECT count(*) FROM verify.import_es i JOIN verify.dump_es d USING (request_id, statistics_name)
        WHERE verify.differ(i.vf, d.vf) OR i.vi IS DISTINCT FROM d.vi OR i.vs IS DISTINCT FROM d.vs));

-- ---- files and configurations ----------------------------------------------------------------------------------
INSERT INTO verify.checks VALUES
 (50, 'file', 'files in the import', 1424, (SELECT count(*) FROM public.file)),
 (51, 'file', 'files without a pair in the dump (name, bucket, path)', 0,
      (SELECT count(*) FROM public.file i WHERE NOT EXISTS (SELECT 1 FROM dump.file d WHERE d.file_name = i.file_name
          AND d.file_bucket IS NOT DISTINCT FROM i.file_bucket AND d.file_path IS NOT DISTINCT FROM i.file_path))),
 (52, 'file', 'files with a different size', 0,
      (SELECT count(*) FROM public.file i JOIN dump.file d ON d.file_name = i.file_name
          AND d.file_bucket IS NOT DISTINCT FROM i.file_bucket AND d.file_path IS NOT DISTINCT FROM i.file_path
        WHERE verify.differ(i.file_size, d.file_size))),
 (53, 'provider_configuration', 'configurations used in the import (provider + memory) absent from the dump', 0,
      (SELECT count(*) FROM (SELECT DISTINCT provider_tag, memory_mb FROM verify.import_se) i
        WHERE NOT EXISTS (SELECT 1 FROM dump.provider_configuration c JOIN dump.provider p USING (provider_id)
                          WHERE p.provider_tag = i.provider_tag AND c.memory_mb = i.memory_mb))),
 (54, 'file', 'files without a hash or with a hash other than the manifest (database/file_hashes.csv)', 0,
      (SELECT count(*) FROM public.file i LEFT JOIN dump.file_hashes h
          ON h.file_name = i.file_name AND h.file_path IS NOT DISTINCT FROM i.file_path
        WHERE i.file_hash_code IS NULL OR h.sha256 IS DISTINCT FROM i.file_hash_code));

-- ---- report ----------------------------------------------------------------------------------------------------
\echo
\echo '== Checks'
SELECT no, area, description, expected, found,
       CASE WHEN found IS NOT DISTINCT FROM expected THEN 'ok' ELSE 'DIFFERENT' END AS result
FROM verify.checks ORDER BY no;

\echo
\echo '== Difference (2), activations: columns that differ from the dump as recorded'
SELECT grp AS "group", count(*) AS activations,
       count(*) FILTER (WHERE 'duration' = ANY (diff_recorded)) AS duration,
       count(*) FILTER (WHERE 'billed_duration' = ANY (diff_recorded)) AS billed_duration,
       count(*) FILTER (WHERE 'consumed_files_transfer_duration' = ANY (diff_recorded)) AS consumed_files_transfer_duration
FROM verify.se_cmp WHERE documented GROUP BY ROLLUP (grp) ORDER BY grp;

\echo
\echo '== Activations different from the dump, other than difference (2), by group, provider, activity and column (empty when none)'
SELECT grp AS "group", provider_tag, activity_name, col AS "column", count(*) AS activations
FROM verify.se_cmp, unnest(diff_recorded) AS col
WHERE NOT documented GROUP BY 1, 2, 3, 4 ORDER BY 1, 2, 3, 4;

\echo
\echo '== Activations that differ from the measured values kept in the dump, by column (empty when none)'
SELECT grp AS "group", provider_tag, activity_name, col AS "column", count(*) AS activations
FROM verify.se_cmp, unnest(diff_measured) AS col GROUP BY 1, 2, 3, 4 ORDER BY 1, 2, 3, 4;

\echo
\echo '== Transfers different from the dump, other than difference (2) (empty when none)'
SELECT s.grp AS "group", s.provider_tag, s.activity_name, c.transfer_type,
       count(*) FILTER (WHERE c.only_import) AS only_import, count(*) FILTER (WHERE c.only_dump) AS only_dump,
       count(*) FILTER (WHERE c.diff_duration) AS duration, count(*) FILTER (WHERE c.diff_size) AS size
FROM verify.ef_cmp c LEFT JOIN verify.se_cmp s USING (request_id)
WHERE (c.only_import OR c.only_dump OR c.diff_duration OR c.diff_size) AND NOT coalesce(c.documented, false)
GROUP BY 1, 2, 3, 4 ORDER BY 1, 2, 3, 4;

\echo
\echo 'Not covered: the test executions of the dump (we_id 1 to 67), which are neither imported nor compared, and the'
\echo 'table file_metrics, which comes from the file_metrics utility, not from this importer.'
