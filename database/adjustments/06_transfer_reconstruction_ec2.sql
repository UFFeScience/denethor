-- =====================================================================================================
-- 06) RECONSTRUCTION OF THE TRANSFER IN THE EC2 EXECUTIONS (runs 1-4, 38 executions, 3,731 activations)
--     Run after 02 and before 05, which carries the adjustment to the makespan:
--         psql -d denethor -v ON_ERROR_STOP=1 -f 06_transfer_reconstruction_ec2.sql
--         psql -d denethor -v ON_ERROR_STOP=1 -f 05_makespan_reconstruction.sql
--     Context: README.md of this folder.
--
-- Why: in the EC2 executions the files were read from and written to the instance disk (the code only
-- transfers with S3 when provider == aws_lambda), and the purpose of those executions was to measure
-- the CPU time of the VM. The scheduling model of the instances assumes that the VM reads from and
-- writes to the bucket with the SAME time per file as the function (read_time_avg / write_time_avg =
-- mean of execution_file.transfer_duration in the Lambda executions). This script puts the database in
-- that regime for the EC2 executions.
--
-- What it does, for the EC2 activations (provider_id = 2) of the executions we 68-302, in the four
-- activities:
--   a) execution_file.transfer_duration = 0 (consumed and produced) receives the mean of
--      transfer_duration of the same (file_name, transfer_type) in the Lambda activations of we 68-302
--      (for the subtrees consumed by the creator, it is the mean by size range of 02; for the other
--      files, the measurement of the function);
--   b) service_execution.consumed/produced_files_transfer_duration = sum of (a) per activation;
--   c) duration += consumed + produced; billed_duration = CEIL(duration) (the relation the EC2 rows
--      already had);
--   d) original_values preserved before any change; flags updated_consumed_duration,
--      updated_produced_duration (new column), updated_duration and updated_billed_duration set.
-- It does not change workflow_execution.duration: rerun 05, which recalculates the makespan from the
-- original.
-- It does not affect the instances: from the EC2 executions they use only vm_cpu_time (an instrumented
-- statistic), never the duration of the activation.
-- Idempotent: each UPDATE only touches rows still in the original state (transfer_duration = 0, flags
-- FALSE); the rule reads only Lambda activations, so it does not change once applied. Reversible with
-- the rollback block at the end.
-- =====================================================================================================

BEGIN;

ALTER TABLE service_execution ADD COLUMN IF NOT EXISTS updated_produced_duration boolean DEFAULT FALSE;
UPDATE service_execution SET updated_produced_duration = FALSE WHERE updated_produced_duration IS NULL;

-- rule: single function time per (file, type)
CREATE TEMP TABLE tmp_transfer_rule ON COMMIT DROP AS
SELECT f.file_name, ef.transfer_type, AVG(ef.transfer_duration) AS avg_ms, COUNT(*) AS n
FROM execution_file ef
JOIN service_execution se ON se.se_id = ef.se_id
JOIN provider_configuration pc ON pc.conf_id = se.provider_conf_id
JOIN file f ON f.file_id = ef.file_id
WHERE pc.provider_id = 1 AND se.we_id BETWEEN 68 AND 302
GROUP BY f.file_name, ef.transfer_type;

-- ---------- 6.0) preliminary check (must return 297009 / 297009 / 0) ----------
-- EC2 rows still at zero, how many have a rule, how many are left without a rule
SELECT COUNT(*) AS linhas_ec2_zero, COUNT(r.avg_ms) AS com_regra, COUNT(*) - COUNT(r.avg_ms) AS sem_regra
FROM execution_file ef
JOIN service_execution se ON se.se_id = ef.se_id
JOIN provider_configuration pc ON pc.conf_id = se.provider_conf_id
JOIN file f ON f.file_id = ef.file_id
LEFT JOIN tmp_transfer_rule r ON r.file_name = f.file_name AND r.transfer_type = ef.transfer_type
WHERE pc.provider_id = 2 AND se.we_id BETWEEN 68 AND 302 AND ef.transfer_duration = 0;

-- ---------- 6.1) service_execution: preserve originals (before any change) ----------
UPDATE service_execution se
SET original_values = json_build_object(
    'se_id', se_id, 'we_id', we_id, 'activity_id', activity_id, 'provider_conf_id', provider_conf_id,
    'start_time', start_time, 'end_time', end_time, 'duration', duration, 'billed_duration', billed_duration,
    'init_duration', init_duration, 'memory_size', memory_size, 'max_memory_used', max_memory_used,
    'consumed_files_count', consumed_files_count, 'consumed_files_size', consumed_files_size,
    'consumed_files_transfer_duration', consumed_files_transfer_duration,
    'produced_files_count', produced_files_count, 'produced_files_size', produced_files_size,
    'produced_files_transfer_duration', produced_files_transfer_duration)::TEXT
WHERE se.original_values IS NULL
  AND se.updated_consumed_duration IS FALSE
  AND se.we_id BETWEEN 68 AND 302
  AND se.provider_conf_id IN (SELECT conf_id FROM provider_configuration WHERE provider_id = 2);
-- expected on the first run: UPDATE 3731; on the following ones: UPDATE 0

-- ---------- 6.2) execution_file: rule by (file, type) on the EC2 rows still at zero ----------
UPDATE execution_file ef
SET transfer_duration = r.avg_ms
FROM service_execution se, provider_configuration pc, file f, tmp_transfer_rule r
WHERE se.se_id = ef.se_id
  AND pc.conf_id = se.provider_conf_id AND pc.provider_id = 2
  AND se.we_id BETWEEN 68 AND 302
  AND f.file_id = ef.file_id
  AND r.file_name = f.file_name AND r.transfer_type = ef.transfer_type
  AND ef.transfer_duration = 0
  AND se.updated_consumed_duration IS FALSE;
-- expected: UPDATE 297009 (288,857 consumed + 8,152 produced); then 0

-- ---------- 6.3) service_execution: consumed/produced = sums; flags ----------
UPDATE service_execution se
SET consumed_files_transfer_duration = t.consumed,
    produced_files_transfer_duration = t.produced,
    updated_consumed_duration = TRUE,
    updated_produced_duration = TRUE
FROM (
    SELECT ef.se_id,
           SUM(CASE WHEN ef.transfer_type = 'consumed' THEN ef.transfer_duration ELSE 0 END) AS consumed,
           SUM(CASE WHEN ef.transfer_type = 'produced' THEN ef.transfer_duration ELSE 0 END) AS produced
    FROM execution_file ef
    GROUP BY ef.se_id
) t
WHERE t.se_id = se.se_id
  AND se.updated_consumed_duration IS FALSE
  AND se.original_values IS NOT NULL
  AND se.we_id BETWEEN 68 AND 302
  AND se.provider_conf_id IN (SELECT conf_id FROM provider_configuration WHERE provider_id = 2);
-- expected: UPDATE 3731; then 0

-- ---------- 6.4) service_execution: duration += consumed + produced; billed = CEIL(duration) -----
UPDATE service_execution se
SET duration = se.duration + se.consumed_files_transfer_duration + se.produced_files_transfer_duration,
    billed_duration = CEIL(se.duration + se.consumed_files_transfer_duration + se.produced_files_transfer_duration),
    updated_duration = TRUE,
    updated_billed_duration = TRUE
WHERE se.updated_produced_duration IS TRUE
  AND se.updated_duration IS FALSE
  AND se.we_id BETWEEN 68 AND 302
  AND se.provider_conf_id IN (SELECT conf_id FROM provider_configuration WHERE provider_id = 2);
-- expected: UPDATE 3731; then 0

-- ---------- 6.5) check (must return 3731 / 0 / 0 / 0 / 0) ----------
SELECT COUNT(*) AS ativacoes_ec2_reconstruidas,
       SUM(CASE WHEN ABS(se.duration - se.consumed_files_transfer_duration - se.produced_files_transfer_duration
                         - (se.original_values::jsonb->>'duration')::numeric) > 0.001 THEN 1 ELSE 0 END) AS duration_incoerente,
       SUM(CASE WHEN se.billed_duration <> CEIL(se.duration) THEN 1 ELSE 0 END) AS billed_incoerente,
       SUM(CASE WHEN ABS(se.consumed_files_transfer_duration - t.consumed) > 0.001
                  OR ABS(se.produced_files_transfer_duration - t.produced) > 0.001 THEN 1 ELSE 0 END) AS soma_ef_incoerente,
       SUM(CASE WHEN se.consumed_files_transfer_duration <= 0 THEN 1 ELSE 0 END) AS consumed_nao_positivo
FROM service_execution se
JOIN (SELECT se_id,
             SUM(CASE WHEN transfer_type = 'consumed' THEN transfer_duration ELSE 0 END) AS consumed,
             SUM(CASE WHEN transfer_type = 'produced' THEN transfer_duration ELSE 0 END) AS produced
      FROM execution_file GROUP BY se_id) t ON t.se_id = se.se_id
WHERE se.updated_produced_duration;

-- summary by n (means per activation, ms)
SELECT we.input_count AS n, wa.activity_name, COUNT(*) AS ativacoes,
       ROUND(AVG((se.original_values::jsonb->>'duration')::numeric), 1) AS dur_original,
       ROUND(AVG(se.consumed_files_transfer_duration)::numeric, 0) AS download,
       ROUND(AVG(se.produced_files_transfer_duration)::numeric, 0) AS upload,
       ROUND(AVG(se.duration)::numeric, 0) AS dur_nova
FROM service_execution se
JOIN workflow_execution we ON we.we_id = se.we_id
JOIN workflow_activity wa ON wa.activity_id = se.activity_id
WHERE se.updated_produced_duration AND we.input_count IN (2, 100)
GROUP BY 1, 2 ORDER BY 1, MIN(wa.activity_id);

COMMIT;

-- ---------- ROLLBACK (not part of the adjustment; run only if it must be undone) ----------
-- Undo 05 first (the rollback block at the end of 05_makespan_reconstruction.sql), then run this
-- block, then run 05_makespan_reconstruction.sql again. In the other order, 05 stops at its check:
-- the 38 EC2 executions no longer have an adjusted activation and keep the reconstructed makespan.
-- Then undo 05 and run it again.
/*
BEGIN;
UPDATE execution_file ef SET transfer_duration = 0
FROM service_execution se
WHERE se.se_id = ef.se_id AND se.updated_produced_duration;
UPDATE service_execution
SET duration = (original_values::jsonb->>'duration')::float,
    billed_duration = (original_values::jsonb->>'billed_duration')::float,
    consumed_files_transfer_duration = (original_values::jsonb->>'consumed_files_transfer_duration')::float,
    produced_files_transfer_duration = (original_values::jsonb->>'produced_files_transfer_duration')::float,
    updated_consumed_duration = FALSE, updated_produced_duration = FALSE,
    updated_duration = FALSE, updated_billed_duration = FALSE
WHERE updated_produced_duration;
COMMIT;
*/
