-- =====================================================================================================
-- 11) DROP THE WORKING TABLES, COLUMNS AND VIEWS
--     Run it after adjustments 01 to 10, from this folder:
--         psql -d denethor -v ON_ERROR_STOP=1 -f 11_drop_working_tables_columns_and_views.sql
--     Dry run: sed 's/^COMMIT;/ROLLBACK;/' 11_drop_working_tables_columns_and_views.sql | \
--              psql -d denethor -v ON_ERROR_STOP=1
--
-- Why: adjustments 01, 02, 05, 06, 07, 09 and 10 keep, in tables and columns of their own, the rows
-- they removed and the values they replaced, so that each of them can be checked and undone. These
-- data are not provenance of the executions: no view, query, export or instance generation reads them.
-- Three convenience views of the development period are in the same situation. The database in its
-- final state keeps only the provenance model; the earlier values remain in the dump of 2025-06-29 and
-- in the CSV files of backup_29-06-2025/.
--
-- What it does:
--   a) drops the quarantine tables and the tables of earlier values:
--        execution_file_duplicates_removed      (adjustment 01; 642,400 rows)
--        execution_statistics_partial_removed   (adjustment 09; 218 rows)
--        execution_statistics_original_values   (adjustment 09; 109 rows)
--        provider_configuration_original_values (adjustment 07; 6 rows)
--        vm_configurations_original_values      (adjustment 10; 5 rows)
--   b) drops the control columns of the time adjustments (02, 05 and 06):
--        service_execution.original_values, updated_duration, updated_billed_duration,
--                          updated_consumed_duration, updated_produced_duration
--        workflow_execution.original_values, updated_duration
--   c) drops the convenience views that no query, export or instance generation reads:
--        vw_service_execution_detail        (each activation joined with its execution, provider,
--                                            activity and file lists)
--        vw_file_metrics_transfer_duration  (percentiles of the measured transfer durations by
--                                            file-size range; adjustment 02 read it)
--        vw_file_metrics_transfer_rate      (the same, as a transfer rate)
--      The two file_metrics views remain defined in src/file_metrics/database/views.sql.
-- Kept: file_original_values (adjustment 03), which the instance generator reads to write the size of
-- the input files as it was in S3; file_metrics, with the measurements of the file_metrics utility; and
-- seven views: vw_file_type, vw_task, vw_service_execution_task and vw_function_catalog, of the
-- provenance model; vw_service_execution_files_agg, on which the two task views are built; vw_file and
-- vw_execution_file_detail, which query Q5 reads.
-- Idempotent: IF EXISTS in every command.
-- Expected result: 14 tables and 7 views in the public schema; the check returns no rows.
-- After this adjustment the scripts 01, 02, 05, 06, 07, 09 and 10 can be neither rerun nor undone in
-- this database: they use the tables, columns and views dropped here. To redo the chain, restore the
-- dump of 2025-06-29 and apply the adjustments in order.
-- Rollback: none in this database; restore the dump of 2025-06-29 and apply the adjustments 01 to 10.
-- =====================================================================================================
BEGIN;
SET LOCAL lock_timeout = '15s';

DROP TABLE IF EXISTS execution_file_duplicates_removed;
DROP TABLE IF EXISTS execution_statistics_partial_removed;
DROP TABLE IF EXISTS execution_statistics_original_values;
DROP TABLE IF EXISTS provider_configuration_original_values;
DROP TABLE IF EXISTS vm_configurations_original_values;

ALTER TABLE service_execution
    DROP COLUMN IF EXISTS original_values,
    DROP COLUMN IF EXISTS updated_duration,
    DROP COLUMN IF EXISTS updated_billed_duration,
    DROP COLUMN IF EXISTS updated_consumed_duration,
    DROP COLUMN IF EXISTS updated_produced_duration;

ALTER TABLE workflow_execution
    DROP COLUMN IF EXISTS original_values,
    DROP COLUMN IF EXISTS updated_duration;

DROP VIEW IF EXISTS vw_service_execution_detail;
DROP VIEW IF EXISTS vw_file_metrics_transfer_duration;
DROP VIEW IF EXISTS vw_file_metrics_transfer_rate;

-- Check: working tables, columns and views that still exist (expected: no rows)
SELECT table_name, NULL::text AS column_name
FROM   information_schema.tables
WHERE  table_schema = 'public'
  AND  (table_name LIKE '%\_removed' OR table_name LIKE '%\_original\_values')
  AND  table_name <> 'file_original_values'
UNION ALL
SELECT table_name, column_name
FROM   information_schema.columns
WHERE  table_schema = 'public'
  AND  table_name IN ('service_execution', 'workflow_execution')
  AND  (column_name = 'original_values' OR column_name LIKE 'updated\_%')
UNION ALL
SELECT table_name, NULL::text
FROM   information_schema.views
WHERE  table_schema = 'public'
  AND  table_name IN ('vw_service_execution_detail', 'vw_file_metrics_transfer_duration',
                      'vw_file_metrics_transfer_rate');

COMMIT;
