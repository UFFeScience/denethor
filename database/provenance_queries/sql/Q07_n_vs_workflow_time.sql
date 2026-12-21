-- ====================================================================================================
-- Q7 | Number of input files (n) x workflow makespan
-- ----------------------------------------------------------------------------------------------------
-- Purpose:     Show how the makespan grows with n in each environment.
--
-- Description: One row per execution, with the makespan (workflow_execution.duration), the execution
--              time of the activations (duration - transfers, summed over the activations; the
--              definition of task_time_cpu in the instance generator) and the count of activations.
-- ----------------------------------------------------------------------------------------------------
-- Scope:       Executions (we_id 68 to 302) in the AWS Lambda and EC2 environments. Total of 228
--              executions.
-- ==== SQL ===========================================================================================
SELECT pc.conf_id, p.provider_tag, pc.memory_mb, we.input_count AS n, we.we_id, we.execution_tag, 
        we.duration / 1000.0 AS workflow_s,
        SUM(se.duration - COALESCE(se.consumed_files_transfer_duration, 0) - COALESCE(se.produced_files_transfer_duration, 0)) / 1000.0 AS cpu_s,
        COUNT(*) AS activations
FROM workflow_execution we
JOIN service_execution se ON se.we_id = we.we_id
JOIN provider_configuration pc ON pc.conf_id = se.provider_conf_id
JOIN provider p ON p.provider_id = pc.provider_id
WHERE we.we_id BETWEEN 68 AND 302
GROUP BY we.we_id, we.execution_tag, we.input_count, we.duration, pc.conf_id, p.provider_tag, pc.memory_mb
ORDER BY pc.conf_id, p.provider_tag, pc.memory_mb, we.input_count, we.we_id;
