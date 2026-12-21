-- =====================================================================================================
-- 05) RECONSTRUCTION OF THE MAKESPAN (workflow_execution.duration) IN THE REGIME OF THE ACTIVATIONS
--     Run after 06_transfer_reconstruction_ec2.sql (and after 04, if it is applied):
--         psql -d denethor -v ON_ERROR_STOP=1 -f 05_makespan_reconstruction.sql
--     Context: README.md of this folder.
--
-- What it does: in the executions whose activations were adjusted (Lambda: creator by 02, and 04 if
-- applied; EC2: the four activities by 06; 228 executions, we 68-302), it stores the measured
-- wall-clock time in workflow_execution.original_values and recalculates
-- duration = measured + sum(se.duration - se.original.duration) over the adjusted activations. Since
-- the activations are invoked in series (RequestResponse), what is added to or discounted from an
-- activation enters the wall-clock time unchanged. This leaves it in the same regime as
-- service_execution (Lambda: original + reconstructed download; EC2: original + download + upload).
-- end_time does not change (it is the measurement).
-- Idempotent by construction: it always recalculates from original_values, so it can be rerun after
-- any new adjustment of the activations. It stops, and the whole transaction is undone, if the check
-- of 5.3 finds an execution out of place (for example, when 02 or 06 was undone before 05). Reversible
-- with the rollback block commented out at the end.
-- =====================================================================================================

BEGIN;

ALTER TABLE workflow_execution ADD COLUMN IF NOT EXISTS original_values text;
ALTER TABLE workflow_execution ADD COLUMN IF NOT EXISTS updated_duration boolean DEFAULT FALSE;
UPDATE workflow_execution SET updated_duration = FALSE WHERE updated_duration IS NULL;

-- ---------- 5.1) preserve the measured wall-clock time (only where none exists yet) ----------
UPDATE workflow_execution we
SET original_values = json_build_object(
    'we_id', we_id, 'execution_tag', execution_tag, 'start_time', start_time, 'end_time', end_time,
    'duration', duration, 'input_count', input_count)::TEXT
WHERE original_values IS NULL
  AND EXISTS (SELECT 1 FROM service_execution se
              WHERE se.we_id = we.we_id AND se.updated_consumed_duration AND se.original_values IS NOT NULL);
-- expected on the first run (after 06): UPDATE 228; on the following ones: UPDATE 0

-- ---------- 5.2) duration = measured + sum of the activation adjustments (recalculated) ----------
UPDATE workflow_execution we
SET duration = (we.original_values::jsonb->>'duration')::float + d.delta,
    updated_duration = TRUE
FROM (
    SELECT se.we_id, SUM(se.duration - (se.original_values::jsonb->>'duration')::float) AS delta
    FROM service_execution se
    WHERE se.updated_consumed_duration AND se.original_values IS NOT NULL
    GROUP BY se.we_id
) d
WHERE d.we_id = we.we_id AND we.original_values IS NOT NULL;
-- expected: UPDATE 228 on every run (recalculation)

-- ---------- 5.3) check (must return 228 / 0 / 0 / 0; the DO block after it stops the script if one of
-- the last three is not 0) ----------
-- incoerente: duration != measured + delta; soma_maior: sum of the activations > makespan (it cannot
-- be, they run in series); sem_ajuste: execution with the flag but without any adjusted activation
SELECT COUNT(*) FILTER (WHERE we.updated_duration) AS reconstruidas,
       SUM(CASE WHEN we.updated_duration AND ABS(we.duration - ((we.original_values::jsonb->>'duration')::float + d.delta)) > 0.001 THEN 1 ELSE 0 END) AS incoerente,
       SUM(CASE WHEN we.updated_duration AND d.soma_se > we.duration THEN 1 ELSE 0 END) AS soma_maior,
       SUM(CASE WHEN we.updated_duration AND d.ajustadas = 0 THEN 1 ELSE 0 END) AS sem_ajuste
FROM workflow_execution we
JOIN (
    SELECT se.we_id,
           SUM(CASE WHEN se.updated_consumed_duration THEN se.duration - (se.original_values::jsonb->>'duration')::float ELSE 0 END) AS delta,
           SUM(se.duration) AS soma_se,
           COUNT(*) FILTER (WHERE se.updated_consumed_duration) AS ajustadas
    FROM service_execution se
    JOIN provider_configuration pc ON pc.conf_id = se.provider_conf_id
    GROUP BY se.we_id
) d ON d.we_id = we.we_id;

DO $$
DECLARE v_incoerente bigint; v_soma_maior bigint; v_sem_ajuste bigint;
BEGIN
    SELECT COUNT(*) FILTER (WHERE ABS(we.duration - ((we.original_values::jsonb->>'duration')::float + d.delta))
                                  > 0.001),
           COUNT(*) FILTER (WHERE d.soma_se > we.duration),
           COUNT(*) FILTER (WHERE d.ajustadas = 0)
    INTO v_incoerente, v_soma_maior, v_sem_ajuste
    FROM workflow_execution we
    JOIN (
        SELECT se.we_id,
               SUM(CASE WHEN se.updated_consumed_duration
                        THEN se.duration - (se.original_values::jsonb->>'duration')::float ELSE 0 END) AS delta,
               SUM(se.duration) AS soma_se,
               COUNT(*) FILTER (WHERE se.updated_consumed_duration) AS ajustadas
        FROM service_execution se
        JOIN provider_configuration pc ON pc.conf_id = se.provider_conf_id
        GROUP BY se.we_id
    ) d ON d.we_id = we.we_id
    WHERE we.updated_duration;
    IF v_incoerente <> 0 OR v_soma_maior <> 0 OR v_sem_ajuste <> 0 THEN
        RAISE EXCEPTION 'check failed: incoerente=% soma_maior=% sem_ajuste=%; if 02 or 06 was undone after 05, '
            'run the rollback block at the end of this script, then this script again',
            v_incoerente, v_soma_maior, v_sem_ajuste;
    END IF;
END $$;
-- expected: DO

-- summary by n x memory (s): measured, reconstructed, ratio
SELECT we.input_count AS n, p.provider_tag, pc.memory_mb, COUNT(*) AS execucoes,
       ROUND(AVG((we.original_values::jsonb->>'duration')::float / 1000)::numeric, 1) AS makespan_medido_s,
       ROUND(AVG(we.duration / 1000)::numeric, 1) AS makespan_reconstruido_s,
       ROUND(AVG(we.duration / (we.original_values::jsonb->>'duration')::float)::numeric, 2) AS razao
FROM workflow_execution we
JOIN (SELECT DISTINCT se.we_id, se.provider_conf_id FROM service_execution se) x ON x.we_id = we.we_id
JOIN provider_configuration pc ON pc.conf_id = x.provider_conf_id
JOIN provider p ON p.provider_id = pc.provider_id
WHERE we.updated_duration AND we.input_count IN (2, 10, 50, 100)
GROUP BY 1, 2, 3 ORDER BY 1, 2, 3;

COMMIT;

-- ---------- ROLLBACK (not part of the adjustment; run only if it must be undone) ----------
/*
BEGIN;
UPDATE workflow_execution
SET duration = (original_values::jsonb->>'duration')::float,
    updated_duration = FALSE
WHERE updated_duration;
COMMIT;
*/
