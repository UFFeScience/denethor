-- ====================================================================================================
-- Q10a | Activation execution time by activity, n and memory
-- ----------------------------------------------------------------------------------------------------
-- Purpose:     Basis for the speedup by activity and n (table by n in the appendix).
--
-- Description: Mean activation execution time = duration - transfers, by (activity, n, memory), with
--              the count of activations.
-- ----------------------------------------------------------------------------------------------------
-- Scope:       Executions (we_id 68 to 302) in the AWS Lambda environment. Total of 190 executions.
-- ==== SQL ===========================================================================================
SELECT wa.activity_id, wa.activity_name, we.input_count AS n, pc.conf_id, p.provider_tag, pc.memory_mb, COUNT(*) AS activations,
       AVG(se.duration - COALESCE(se.consumed_files_transfer_duration, 0) - COALESCE(se.produced_files_transfer_duration, 0)) AS cpu_ms
FROM service_execution se
JOIN workflow_execution we ON we.we_id = se.we_id
JOIN workflow_activity wa ON wa.activity_id = se.activity_id
JOIN provider_configuration pc ON pc.conf_id = se.provider_conf_id
JOIN provider p ON p.provider_id = pc.provider_id
WHERE p.provider_tag = 'aws_lambda' AND we.we_id BETWEEN 68 AND 302
GROUP BY wa.activity_id, wa.activity_name, we.input_count, pc.conf_id, p.provider_tag, pc.memory_mb
ORDER BY wa.activity_id, wa.activity_name, we.input_count, pc.conf_id, p.provider_tag, pc.memory_mb;
