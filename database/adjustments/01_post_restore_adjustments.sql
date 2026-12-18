-- =====================================================================================================
-- POST-RESTORE ADJUSTMENTS OF THE PROVENANCE DATABASE (Denethor)
-- Run right after restoring the dump (pg_dump_29_06_2025.backup or equivalent):
--     psql -d denethor -v ON_ERROR_STOP=1 -f 01_post_restore_adjustments.sql
-- Runs before 07: the view vw_function_catalog uses the column pc.cpu, which 07 renames to vcpu. If run
-- after 07, the script fails and nothing is changed. Before 07, it can be run more than once; it only
-- changes what is not yet in the expected state.
-- Everything runs in a single transaction; any error undoes the three operations.
--
-- 1) Timeout of the AWS Lambda configurations: the dump has the nominal values of the former
--    conf/provider.json (30/45/300 s); the deployed timeout was the AWS maximum (900 s). Evidence:
--    maf_database_creator at 128 MB with durations of up to 91.7 s without error; 2024 logs with
--    "Task timed out after 900 s".
-- 2) Duplicates in execution_file: the dump contains 642,400 duplicated rows (identical pairs on
--    (se_id, file_id, transfer_type), all in maf_database_creator / AWS Lambda / consumed,
--    2025-04-25/26).
--    service_execution.consumed_files_count matches the deduplicated count; no FK references
--    execution_file. The row with the highest ef_id of each group is removed and kept in
--    execution_file_duplicates_removed (reversible:
--    INSERT INTO execution_file SELECT * FROM execution_file_duplicates_removed).
-- 3) Views vw_file (display name of the mafdb files: first 8 hexadecimal digits of the hash),
--    vw_execution_file_detail (file x activation x activity x execution x provider), used by queries
--    Q1 and Q5, and vw_function_catalog (derived Function Catalog: activity x configuration x
--    deployment conventions).
-- =====================================================================================================
\set ON_ERROR_STOP on
BEGIN;

-- ---------- 1) timeout = 900 s in the AWS Lambda configurations ----------
WITH upd AS (
    UPDATE provider_configuration pc
    SET timeout = 900
    FROM provider p
    WHERE p.provider_id = pc.provider_id AND p.provider_tag = 'aws_lambda' AND pc.timeout IS DISTINCT FROM 900
    RETURNING pc.conf_id
)
SELECT count(*) AS configuracoes_lambda_ajustadas_para_900s FROM upd;

-- ---------- 2) removal of the execution_file duplicates ----------
CREATE TABLE IF NOT EXISTS execution_file_duplicates_removed (LIKE execution_file INCLUDING ALL);
COMMENT ON TABLE execution_file_duplicates_removed IS
  'Linhas duplicadas removidas de execution_file pelo script ajustes_pos_recuperacao_backup.sql (maior ef_id de cada grupo se_id/file_id/transfer_type). Restaurar com INSERT INTO execution_file SELECT * FROM execution_file_duplicates_removed.';

WITH dup AS (
    SELECT ef_id
    FROM (SELECT ef_id, ROW_NUMBER() OVER (PARTITION BY se_id, file_id, transfer_type ORDER BY ef_id) AS rn
          FROM execution_file) x
    WHERE rn > 1
),
moved AS (
    INSERT INTO execution_file_duplicates_removed
    SELECT ef.* FROM execution_file ef JOIN dup USING (ef_id)
    ON CONFLICT DO NOTHING
    RETURNING ef_id
),
deleted AS (
    DELETE FROM execution_file ef USING dup WHERE ef.ef_id = dup.ef_id
    RETURNING ef.ef_id
)
SELECT (SELECT count(*) FROM moved)   AS duplicatas_preservadas,
       (SELECT count(*) FROM deleted) AS duplicatas_removidas;

-- ---------- 3) views (not in the dump; in database/maintenance/database_views.sql) ----------
-- vw_file: the file table with a display name. For the mafdb_<sha256>.json dictionaries the display
-- name keeps only the first 8 hexadecimal digits of the hash (unique among the 240 dictionaries in the
-- database); the other files keep their name. Presentation only: the identity is still file_id / the
-- full file_name.
CREATE OR REPLACE VIEW vw_file AS
    SELECT f.*,
           CASE WHEN f.file_name LIKE 'mafdb\_%.json'
                THEN 'mafdb_' || substr(f.file_name, 7, 8) || '.json'
                ELSE f.file_name
           END AS file_display_name
    FROM file f;

-- vw_execution_file_detail: one row per (activation, file, transfer type), with the file, the
-- activation, the activity, the workflow execution and the provider already resolved. It simplifies
-- file-level queries (e.g. queries Q1 and Q5). file_display_name comes from vw_file.
CREATE OR REPLACE VIEW vw_execution_file_detail AS
    SELECT
        ef.ef_id,
        ef.se_id,
        se.we_id,
        we.execution_tag,
        wa.activity_id,
        wa.activity_name,
        pr.provider_tag,
        pr.provider_name,
        pc.memory_mb AS provider_memory_mb,
        ef.transfer_type,
        ef.transfer_duration,
        f.file_id,
        f.file_name,
        f.file_bucket,
        f.file_path,
        f.file_size,
        se.start_time,
        se.end_time,
        f.file_display_name
    FROM execution_file ef
    JOIN vw_file f ON f.file_id = ef.file_id
    JOIN service_execution se ON se.se_id = ef.se_id
    JOIN workflow_execution we ON we.we_id = se.we_id
    JOIN workflow_activity wa ON wa.activity_id = se.activity_id
    JOIN provider_configuration pc ON pc.conf_id = se.provider_conf_id
    JOIN provider pr ON pr.provider_id = pc.provider_id;

-- vw_function_catalog: materializes the "Function Catalog" of the Denethor architecture from what the
-- database already records (activity x provider configuration actually used in activations) and from
-- the deployment conventions (scripts/aws/lambda/deploy_lambda_function.sh): function name =
-- <activity>_<memory> on AWS Lambda, handler = <activity>.handler, log group =
-- /aws/lambda/<function>. It does not include credentials or region (they stay in the .env).
-- Derived, with no ingestion of its own.
CREATE OR REPLACE VIEW vw_function_catalog AS
    SELECT
        wa.activity_id,
        wa.activity_name,
        pr.provider_id,
        pr.provider_tag,
        pr.provider_name,
        pc.conf_id,
        pc.memory_mb,
        pc.timeout AS timeout_s,
        pc.cpu,
        pc.storage_mb,
        CASE WHEN pr.provider_tag = 'aws_lambda' THEN wa.activity_name || '_' || pc.memory_mb ELSE wa.activity_name END AS function_name,
        wa.activity_name || '.handler' AS handler,
        CASE WHEN pr.provider_tag = 'aws_lambda' THEN '/aws/lambda/' || wa.activity_name || '_' || pc.memory_mb ELSE NULL END AS log_group,
        CASE WHEN pr.provider_tag = 'aws_lambda' THEN 'sdk (boto3 lambda.invoke, RequestResponse)'
             WHEN pr.provider_tag = 'aws_ec2'    THEN 'executor local na instancia (invoker_local)'
             ELSE 'invoker_local' END AS invocation,
        COUNT(se.se_id) AS activations,
        MIN(se.start_time) AS first_activation,
        MAX(se.start_time) AS last_activation
    FROM workflow_activity wa
    JOIN service_execution se ON se.activity_id = wa.activity_id
    JOIN provider_configuration pc ON pc.conf_id = se.provider_conf_id
    JOIN provider pr ON pr.provider_id = pc.provider_id
    GROUP BY wa.activity_id, wa.activity_name, pr.provider_id, pr.provider_tag, pr.provider_name,
             pc.conf_id, pc.memory_mb, pc.timeout, pc.cpu, pc.storage_mb;

-- ---------- final check ----------
SELECT p.provider_name, pc.conf_id, pc.memory_mb, pc.timeout, pc.storage_mb
FROM provider p JOIN provider_configuration pc ON pc.provider_id = p.provider_id
ORDER BY p.provider_name, pc.memory_mb;

SELECT (SELECT count(*) FROM execution_file) AS execution_file_linhas,
       (SELECT count(*) FROM (SELECT 1 FROM execution_file GROUP BY se_id, file_id, transfer_type HAVING count(*) > 1) g) AS grupos_duplicados_restantes,
       (SELECT count(*) FROM execution_file_duplicates_removed) AS duplicatas_preservadas_total,
       (SELECT count(*) FROM service_execution se
         WHERE se.consumed_files_count IS DISTINCT FROM (SELECT count(*) FROM execution_file ef WHERE ef.se_id = se.se_id AND ef.transfer_type = 'consumed')) AS ativacoes_com_contador_consumed_divergente;

COMMIT;
