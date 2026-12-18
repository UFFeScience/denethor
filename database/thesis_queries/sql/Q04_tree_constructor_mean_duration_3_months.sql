-- ====================================================================================================
-- Q4 | Mean duration of tree_constructor activations in the last three months, per configuration
-- ----------------------------------------------------------------------------------------------------
-- Purpose:     Estimate the mean duration of a tree_constructor activation by provider configuration
--              (memory and vCPU), with the number of activations aggregated, and the total over all of
--              them.
--
-- Description: Since the database is a copy frozen in time, the reference date is that of the last
--              recorded activation, not the current date. GROUPING SETS produces the rows by
--              configuration and the total row (null provider_name).
-- ----------------------------------------------------------------------------------------------------
-- Scope:       Executions (we_id 68 to 302) in the AWS Lambda and EC2 environments, with activations
--              started in the three months before the last recorded activation (2025-03-09 to
--              2025-06-09, a window that contains all of them).
--              Total of 228 executions.
-- ==== SQL ===========================================================================================
SELECT wa.activity_name, p.provider_name, pc.memory_mb, pc.vcpu,
       COUNT(*) AS activations, AVG(se.duration) AS average_duration
FROM workflow_activity wa
JOIN service_execution se ON se.activity_id = wa.activity_id
JOIN provider_configuration pc ON pc.conf_id = se.provider_conf_id
JOIN provider p ON p.provider_id = pc.provider_id
WHERE wa.activity_name = 'tree_constructor'
  AND se.we_id BETWEEN 68 AND 302
  AND se.start_time >= ((SELECT MAX(start_time) FROM service_execution) - INTERVAL '3 months')
GROUP BY GROUPING SETS ((wa.activity_name, p.provider_name, pc.memory_mb, pc.vcpu), (wa.activity_name))
ORDER BY GROUPING(p.provider_name), p.provider_name DESC, pc.memory_mb;
