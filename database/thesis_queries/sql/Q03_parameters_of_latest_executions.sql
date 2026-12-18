-- ====================================================================================================
-- Q3 | Parameter combinations used by the activations and the latest execution in each configuration
-- ----------------------------------------------------------------------------------------------------
-- Purpose:     Retrieve the combinations of function parameters (memory, vCPU, timeout and storage)
--              used by each activity, with the most recent date in each combination.
--
-- Description: ROW_NUMBER by (activity, configuration), in descending order of start. The most recent
--              activations in all configurations are from the executions with 100 inputs.
-- ----------------------------------------------------------------------------------------------------
-- Scope:       Executions (we_id 68 to 302) in the AWS Lambda and EC2 environments. Total of 228
--              executions.
-- ==== SQL ===========================================================================================
WITH t_activations AS (
    SELECT wa.activity_id, wa.activity_name, se.we_id, se.provider_conf_id, se.start_time,
           ROW_NUMBER() OVER (PARTITION BY wa.activity_name, se.provider_conf_id
                              ORDER BY se.start_time DESC) AS rn
    FROM workflow_activity wa
    JOIN service_execution se ON se.activity_id = wa.activity_id
    WHERE se.we_id BETWEEN 68 AND 302
)
SELECT ta.activity_name, p.provider_name, pc.memory_mb, pc.vcpu, pc.timeout, pc.storage_mb,
       we.execution_tag, ta.start_time AS last_activation
FROM t_activations ta
JOIN workflow_execution we ON we.we_id = ta.we_id
JOIN provider_configuration pc ON pc.conf_id = ta.provider_conf_id
JOIN provider p ON p.provider_id = pc.provider_id
WHERE ta.rn = 1
ORDER BY ta.activity_id, p.provider_name DESC, pc.memory_mb;
