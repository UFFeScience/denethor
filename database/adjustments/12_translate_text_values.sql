-- =====================================================================================================
-- 12) TRANSLATE THE TEXT VALUES THAT THE ADJUSTMENTS WROTE IN PORTUGUESE
--     Run after adjustment 11, from this folder:
--         psql -d denethor -v ON_ERROR_STOP=1 -f 12_translate_text_values.sql
--     Dry run: sed 's/^COMMIT;/ROLLBACK;/' 12_translate_text_values.sql | \
--              psql -d denethor -v ON_ERROR_STOP=1
--
-- Why: three text values of the final state are data written by earlier adjustments, in Portuguese.
-- No query, export, test or code of the repository reads them, so the translation changes no result.
-- The earlier scripts are not edited: they are the record of what was applied, and 08 and 03 still
-- write the Portuguese text when run on the dump of 2025-06-29.
--
-- What it does (exact old text -> new text; the number in parentheses and the punctuation stay):
--   a) workflow_execution.info (adjustment 08; 15 rows), in the form CODE (n) or CODE (n): detail:
--        SEM_INVOCACAO -> NOT_INVOKED                  NAO_IMPORTADA -> NOT_IMPORTED
--        IMPORTACAO_INCOMPLETA -> INCOMPLETE_IMPORT    ETAPAS_PARCIAIS -> PARTIAL_ACTIVITIES
--        ESTATISTICAS_NAO_IMPORTADAS -> STATISTICS_NOT_IMPORTED
--      and the details (invocada so tree_constructor, invocadas as quatro etapas, agregador invocado
--      sem log, so tree_constructor, tree e subtree, tree e subtree das 201 entradas) into English;
--   b) file_original_values.reason (adjustment 03; 201 rows, one distinct value);
--   c) the view vw_function_catalog: the literal of the column invocation for aws_ec2, now
--      'local executor on the instance (invoker_local)'. Same columns, same order, same types; the
--      definition is the one of ../maintenance/database_views.sql.
-- Idempotent: each UPDATE joins on the exact old value, so a second run finds no row; the view is
-- recreated with CREATE OR REPLACE.
-- Expected result: UPDATE 15 / UPDATE 201 / CREATE VIEW; in a new run, UPDATE 0 / UPDATE 0 /
-- CREATE VIEW; the check returns no rows.
-- Rollback: the commented block at the end of the script (inverse mapping and the old view).
-- =====================================================================================================
BEGIN;
SET LOCAL lock_timeout = '15s';

-- a) workflow_execution.info
WITH t (old_info, new_info) AS (VALUES
    ('SEM_INVOCACAO (0)',
     'NOT_INVOKED (0)'),
    ('NAO_IMPORTADA (0): invocada só tree_constructor',
     'NOT_IMPORTED (0): only tree_constructor invoked'),
    ('NAO_IMPORTADA (0): invocadas as quatro etapas',
     'NOT_IMPORTED (0): the four activities invoked'),
    ('IMPORTACAO_INCOMPLETA (15): agregador invocado, sem log',
     'INCOMPLETE_IMPORT (15): aggregator invoked, no log'),
    ('ETAPAS_PARCIAIS (2): só tree_constructor',
     'PARTIAL_ACTIVITIES (2): only tree_constructor'),
    ('ETAPAS_PARCIAIS (4): tree e subtree',
     'PARTIAL_ACTIVITIES (4): tree and subtree'),
    ('ETAPAS_PARCIAIS (402): tree e subtree das 201 entradas',
     'PARTIAL_ACTIVITIES (402): tree and subtree of the 201 inputs'),
    ('ESTATISTICAS_NAO_IMPORTADAS (7)',
     'STATISTICS_NOT_IMPORTED (7)')
)
UPDATE workflow_execution we
SET    info = t.new_info
FROM   t
WHERE  we.info = t.old_info;

-- b) file_original_values.reason
WITH t (old_reason, new_reason) AS (VALUES (
    'file_size da copia CRLF no S3; corrigido para a versao LF do repo (script 03)',
    'file_size of the CRLF copy in S3; corrected to the LF version of the repository (adjustment 03)'
))
UPDATE file_original_values f
SET    reason = t.new_reason
FROM   t
WHERE  f.reason = t.old_reason;

-- c) vw_function_catalog (definition of ../maintenance/database_views.sql)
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
        pc.vcpu,
        pc.storage_mb,
        CASE WHEN pr.provider_tag = 'aws_lambda' THEN wa.activity_name || '_' || pc.memory_mb
             ELSE wa.activity_name END AS function_name,
        wa.activity_name || '.handler' AS handler,
        CASE WHEN pr.provider_tag = 'aws_lambda'
             THEN '/aws/lambda/' || wa.activity_name || '_' || pc.memory_mb
             ELSE NULL END AS log_group,
        CASE WHEN pr.provider_tag = 'aws_lambda' THEN 'sdk (boto3 lambda.invoke, RequestResponse)'
             WHEN pr.provider_tag = 'aws_ec2'    THEN 'local executor on the instance (invoker_local)'
             ELSE 'invoker_local' END AS invocation,
        COUNT(se.se_id) AS activations,
        MIN(se.start_time) AS first_activation,
        MAX(se.start_time) AS last_activation
    FROM workflow_activity wa
    JOIN service_execution se ON se.activity_id = wa.activity_id
    JOIN provider_configuration pc ON pc.conf_id = se.provider_conf_id
    JOIN provider pr ON pr.provider_id = pc.provider_id
    GROUP BY wa.activity_id, wa.activity_name, pr.provider_id, pr.provider_tag, pr.provider_name,
             pc.conf_id, pc.memory_mb, pc.timeout, pc.vcpu, pc.storage_mb;

-- Check: values still in Portuguese in the three places (expected: no rows)
SELECT 'workflow_execution.info' AS place, we_id::text AS key, info AS value
FROM   workflow_execution
WHERE  info ~ '[^ -~]'
   OR  info ~ '(SEM_INVOCACAO|NAO_IMPORTADA|IMPORTACAO_INCOMPLETA|ETAPAS_PARCIAIS|ESTATISTICAS_NAO)'
UNION ALL
SELECT 'file_original_values.reason', file_id::text, reason
FROM   file_original_values
WHERE  reason ~ '[^ -~]'
   OR  reason ~ '(da copia|corrigido|versao LF)'
UNION ALL
SELECT 'vw_function_catalog', viewname, NULL::text
FROM   pg_views
WHERE  schemaname = 'public'
  AND  viewname = 'vw_function_catalog'
  AND  definition LIKE '%executor local na instancia%';

COMMIT;

-- ---------- rollback (to undo after applying; the inverse of the mapping above) ----------
-- BEGIN;
-- WITH t (old_info, new_info) AS (VALUES
--     ('SEM_INVOCACAO (0)',
--      'NOT_INVOKED (0)'),
--     ('NAO_IMPORTADA (0): invocada só tree_constructor',
--      'NOT_IMPORTED (0): only tree_constructor invoked'),
--     ('NAO_IMPORTADA (0): invocadas as quatro etapas',
--      'NOT_IMPORTED (0): the four activities invoked'),
--     ('IMPORTACAO_INCOMPLETA (15): agregador invocado, sem log',
--      'INCOMPLETE_IMPORT (15): aggregator invoked, no log'),
--     ('ETAPAS_PARCIAIS (2): só tree_constructor',
--      'PARTIAL_ACTIVITIES (2): only tree_constructor'),
--     ('ETAPAS_PARCIAIS (4): tree e subtree',
--      'PARTIAL_ACTIVITIES (4): tree and subtree'),
--     ('ETAPAS_PARCIAIS (402): tree e subtree das 201 entradas',
--      'PARTIAL_ACTIVITIES (402): tree and subtree of the 201 inputs'),
--     ('ESTATISTICAS_NAO_IMPORTADAS (7)',
--      'STATISTICS_NOT_IMPORTED (7)')
-- )
-- UPDATE workflow_execution we
-- SET    info = t.old_info
-- FROM   t
-- WHERE  we.info = t.new_info;
--
-- WITH t (old_reason, new_reason) AS (VALUES (
--     'file_size da copia CRLF no S3; corrigido para a versao LF do repo (script 03)',
--     'file_size of the CRLF copy in S3; corrected to the LF version of the repository (adjustment 03)'
-- ))
-- UPDATE file_original_values f
-- SET    reason = t.old_reason
-- FROM   t
-- WHERE  f.reason = t.new_reason;
--
-- -- the view: rerun the CREATE OR REPLACE VIEW vw_function_catalog above with the literal
-- -- 'executor local na instancia (invoker_local)' in place of 'local executor on the instance
-- -- (invoker_local)' (same columns).
-- COMMIT;
