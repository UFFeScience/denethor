-- =====================================================================================================
-- 08) MARKING OF THE EXECUTIONS WITHOUT ACTIVATIONS OR INCOMPLETE (workflow_execution.info)
--         psql -d denethor -v ON_ERROR_STOP=1 -f 08_mark_incomplete_executions.sql
--     Context: README.md of this folder. All are tests from 2025-03 to 2025-04, outside the execution
--     groups (we 68-302).
--
-- What it does: writes to workflow_execution.info (free text, null in the 267 executions of the dump)
-- a code with the number of recorded activations in parentheses, in the 15 executions in which the
-- workflow was not imported in full. The diagnosis comes from runtime_data, where the orchestrator
-- stores the request_id of each invoked step (tree_files, subtree_files, intermediate_mafdb_files,
-- final_mafdb_file), compared with the activations in service_execution, which only exist when the log
-- was imported. None of these executions has a log in resources/logs, except 66 (which is complete for
-- the configured steps).
--   SEM_INVOCACAO               no step invoked
--   NAO_IMPORTADA               steps invoked, no activation imported
--   IMPORTACAO_INCOMPLETA       all steps invoked, part of the activations imported
--   ETAPAS_PARCIAIS             workflow configured with only the first steps (imported in full)
--   ESTATISTICAS_NAO_IMPORTADAS activations imported without any custom statistic
-- The number in parentheses is counted in service_execution at run time; the script aborts if it
-- differs from the expected one.
-- Idempotent; aborts if any of these executions already has another text in info. Reversible with the
-- commented block.
-- =====================================================================================================

BEGIN;

CREATE TEMP TABLE _marca ON COMMIT DROP AS
SELECT m.we_id, m.codigo, m.ativ_esperadas, m.detalhe,
       (SELECT COUNT(*) FROM service_execution se WHERE se.we_id = m.we_id) AS ativ
FROM (VALUES
    (47, 'SEM_INVOCACAO',               0,   NULL),
    ( 1, 'NAO_IMPORTADA',               0,   'invocada só tree_constructor'),
    ( 2, 'NAO_IMPORTADA',               0,   'invocada só tree_constructor'),
    ( 3, 'NAO_IMPORTADA',               0,   'invocada só tree_constructor'),
    ( 5, 'NAO_IMPORTADA',               0,   'invocada só tree_constructor'),
    (17, 'NAO_IMPORTADA',               0,   'invocadas as quatro etapas'),
    (20, 'NAO_IMPORTADA',               0,   'invocadas as quatro etapas'),
    (59, 'NAO_IMPORTADA',               0,   'invocadas as quatro etapas'),
    (18, 'IMPORTACAO_INCOMPLETA',       15,  'agregador invocado, sem log'),
    ( 4, 'ETAPAS_PARCIAIS',             2,   'só tree_constructor'),
    ( 6, 'ETAPAS_PARCIAIS',             2,   'só tree_constructor'),
    ( 7, 'ETAPAS_PARCIAIS',             2,   'só tree_constructor'),
    (65, 'ETAPAS_PARCIAIS',             4,   'tree e subtree'),
    (66, 'ETAPAS_PARCIAIS',             402, 'tree e subtree das 201 entradas'),
    (57, 'ESTATISTICAS_NAO_IMPORTADAS', 7,   NULL)
) AS m(we_id, codigo, ativ_esperadas, detalhe);

-- ---------- 8.1) assumptions: counts and steps of runtime_data match; info is free ----------
DO $$
DECLARE v_ativ int; v_etapas int; v_ocupado int; v_estat int;
BEGIN
    SELECT COUNT(*) INTO v_ativ FROM _marca WHERE ativ <> ativ_esperadas;
    -- steps with request_id in runtime_data, in the order tree / subtree / creator / aggregator
    SELECT COUNT(*) INTO v_etapas FROM _marca m JOIN workflow_execution we ON we.we_id = m.we_id
    WHERE (SELECT COUNT(*) FROM unnest(ARRAY['tree_files', 'subtree_files', 'intermediate_mafdb_files', 'final_mafdb_file']) k
           WHERE jsonb_typeof(we.runtime_data::jsonb -> k) = 'array' AND jsonb_array_length(we.runtime_data::jsonb -> k) > 0)
          <> CASE WHEN m.we_id = 47 THEN 0
                  WHEN m.we_id IN (1, 2, 3, 5, 4, 6, 7) THEN 1
                  WHEN m.we_id IN (65, 66) THEN 2
                  ELSE 4 END;
    SELECT COUNT(*) INTO v_ocupado FROM _marca m JOIN workflow_execution we ON we.we_id = m.we_id
    WHERE we.info IS NOT NULL
      AND we.info <> m.codigo || ' (' || m.ativ || ')' || COALESCE(': ' || m.detalhe, '');
    SELECT COUNT(*) INTO v_estat FROM execution_statistics es JOIN service_execution se ON se.se_id = es.se_id WHERE se.we_id = 57;
    IF v_ativ <> 0 OR v_etapas <> 0 OR v_ocupado <> 0 OR v_estat <> 0 THEN
        RAISE EXCEPTION 'premissa falhou: contagem divergente=% etapas divergentes=% info ocupado=% estat_57=%',
            v_ativ, v_etapas, v_ocupado, v_estat;
    END IF;
END $$;

-- ---------- 8.2) marking ----------
UPDATE workflow_execution we
SET info = m.codigo || ' (' || m.ativ || ')' || COALESCE(': ' || m.detalhe, '')
FROM _marca m
WHERE m.we_id = we.we_id
  AND we.info IS DISTINCT FROM m.codigo || ' (' || m.ativ || ')' || COALESCE(': ' || m.detalhe, '');
-- expected: UPDATE 15 on the first run; then UPDATE 0

-- ---------- 8.3) check (must return 15 / 8 / 7 / 259) ----------
-- marked; marked without activation; marked with activation; executions with activations in the
-- database (unchanged)
SELECT COUNT(*) FILTER (WHERE info IS NOT NULL) AS marcadas,
       COUNT(*) FILTER (WHERE info IS NOT NULL AND NOT EXISTS (SELECT 1 FROM service_execution se WHERE se.we_id = we.we_id)) AS sem_ativacao,
       COUNT(*) FILTER (WHERE info IS NOT NULL AND EXISTS (SELECT 1 FROM service_execution se WHERE se.we_id = we.we_id)) AS com_ativacao,
       COUNT(*) FILTER (WHERE EXISTS (SELECT 1 FROM service_execution se WHERE se.we_id = we.we_id)) AS execucoes_com_ativacoes
FROM workflow_execution we;

SELECT we_id, info FROM workflow_execution WHERE info IS NOT NULL ORDER BY we_id;

COMMIT;

-- ---------- rollback (to undo after applying; info was null in the 15) ----------
-- BEGIN;
-- UPDATE workflow_execution SET info = NULL WHERE we_id IN (1, 2, 3, 4, 5, 6, 7, 17, 18, 20, 47, 57, 59, 65, 66);
-- COMMIT;
