-- =====================================================================================================
-- 09) NORMALIZATION OF THE STATISTICS IN THE OLD FORMAT (test executions we 8-45)
--         psql -d denethor -v ON_ERROR_STOP=1 -f 09_normalize_old_format_statistics.sql
--     Context: README.md of this folder. The test executions from 2025-03-06 to 2025-04-04 (we 8-45,
--     outside the execution groups; 20 of them with activations) recorded the custom statistics in a
--     format earlier than the current one (the statistics of each activity in conf/workflow_spec.json):
--
-- (1) subtree_constructor recorded its internal duration as tree_duration (statistics_id 1) instead
--     of subtree_duration (2): 109 records. The value is the same timer; in the run1 twins (same input
--     and memory) the subtree_duration matches (e.g. 14.0 x 14.1 ms; 2.8 x 2.6 ms). They change to
--     statistics_id 2; the previous id stays in execution_statistics_original_values.
-- (2) maf_database_creator recorded max_maf_partial (4) and maf_database_partial (5), removed from
--     the configuration in commit 4063cc4 (2025-04-18): 218 records, all with value_float,
--     value_integer and value_string null (no data). They go to the quarantine table
--     execution_statistics_partial_removed (same structure as execution_statistics) and leave the
--     table. Rows 4 and 5 of the statistics catalog stay.
--
-- No query of the thesis reads these executions (scopes on we 68-302 or specific executions), and the
-- instances use only the execution groups 1 to 4. Idempotent; reversible with the block commented out
-- at the end.
-- =====================================================================================================

BEGIN;

CREATE TABLE IF NOT EXISTS execution_statistics_original_values (
    es_id         integer     NOT NULL PRIMARY KEY REFERENCES execution_statistics(es_id),
    statistics_id integer     NOT NULL,
    reason        text        NOT NULL,
    adjusted_at   timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS execution_statistics_partial_removed (LIKE execution_statistics INCLUDING ALL);

-- ---------- 9.1) assumptions (they abort the transaction if they fail) ----------
DO $$
DECLARE v_fora int; v_dupl int; v_cheio int; v_fora_p int;
BEGIN
    -- tree_duration in subtree_constructor only in we 8-45
    SELECT COUNT(*) INTO v_fora FROM execution_statistics es JOIN service_execution se ON se.se_id = es.se_id
    WHERE se.activity_id = 2 AND es.statistics_id = 1 AND se.we_id NOT BETWEEN 8 AND 45;
    -- none of these activations already has subtree_duration (the rename cannot generate a duplicate)
    SELECT COUNT(*) INTO v_dupl FROM execution_statistics es JOIN service_execution se ON se.se_id = es.se_id
    WHERE se.activity_id = 2 AND es.statistics_id = 1
      AND EXISTS (SELECT 1 FROM execution_statistics x WHERE x.se_id = es.se_id AND x.statistics_id = 2);
    -- *_partial without any value and only in we 8-45
    SELECT COUNT(*) INTO v_cheio FROM execution_statistics
    WHERE statistics_id IN (4, 5) AND (value_float IS NOT NULL OR value_integer IS NOT NULL OR value_string IS NOT NULL);
    SELECT COUNT(*) INTO v_fora_p FROM execution_statistics es JOIN service_execution se ON se.se_id = es.se_id
    WHERE es.statistics_id IN (4, 5) AND se.we_id NOT BETWEEN 8 AND 45;
    IF v_fora <> 0 OR v_dupl <> 0 OR v_cheio <> 0 OR v_fora_p <> 0 THEN
        RAISE EXCEPTION 'assumption failed: tree_duration outside 8-45=% duplicate=% partial with a value=% partial outside 8-45=%',
            v_fora, v_dupl, v_cheio, v_fora_p;
    END IF;
END $$;

-- ---------- 9.2) subtree_constructor: tree_duration -> subtree_duration ----------
INSERT INTO execution_statistics_original_values (es_id, statistics_id, reason)
SELECT es.es_id, es.statistics_id, 'subtree_constructor gravou tree_duration no formato antigo (we 8-45); passa a subtree_duration'
FROM execution_statistics es JOIN service_execution se ON se.se_id = es.se_id
WHERE se.activity_id = 2 AND es.statistics_id = 1
ON CONFLICT (es_id) DO NOTHING;
-- expected: INSERT 0 109 on the first run; then INSERT 0 0

UPDATE execution_statistics es
SET statistics_id = 2
FROM service_execution se
WHERE se.se_id = es.se_id AND se.activity_id = 2 AND es.statistics_id = 1;
-- expected: UPDATE 109 on the first run; then UPDATE 0

-- ---------- 9.3) maf_database_creator: quarantine of the empty *_partial ----------
INSERT INTO execution_statistics_partial_removed
SELECT * FROM execution_statistics WHERE statistics_id IN (4, 5)
ON CONFLICT (es_id) DO NOTHING;
-- expected: INSERT 0 218 on the first run; then INSERT 0 0

DELETE FROM execution_statistics es
WHERE es.statistics_id IN (4, 5)
  AND EXISTS (SELECT 1 FROM execution_statistics_partial_removed r WHERE r.es_id = es.es_id);
-- expected: DELETE 218 on the first run; then DELETE 0

-- ---------- 9.4) check (must return 0 / 0 / 109 / 218 / 7) ----------
-- tree_duration remaining in subtree; *_partial remaining; originals stored; in quarantine;
-- (activity, statistic) pairs in the whole database (7, those of the current format, even without a
-- scope by execution)
SELECT (SELECT COUNT(*) FROM execution_statistics es JOIN service_execution se ON se.se_id = es.se_id
        WHERE se.activity_id = 2 AND es.statistics_id = 1) AS tree_duration_em_subtree,
       (SELECT COUNT(*) FROM execution_statistics WHERE statistics_id IN (4, 5)) AS partial_restante,
       (SELECT COUNT(*) FROM execution_statistics_original_values) AS originais,
       (SELECT COUNT(*) FROM execution_statistics_partial_removed) AS quarentena,
       (SELECT COUNT(DISTINCT (se.activity_id, es.statistics_id)) FROM execution_statistics es
        JOIN service_execution se ON se.se_id = es.se_id) AS pares_atividade_estatistica;

COMMIT;

-- ---------- rollback (to undo after applying) ----------
-- BEGIN;
-- INSERT INTO execution_statistics SELECT * FROM execution_statistics_partial_removed ON CONFLICT (es_id) DO NOTHING;
-- UPDATE execution_statistics es SET statistics_id = o.statistics_id
--   FROM execution_statistics_original_values o WHERE o.es_id = es.es_id;
-- DROP TABLE execution_statistics_original_values;
-- DROP TABLE execution_statistics_partial_removed;
-- COMMIT;
