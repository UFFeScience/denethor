-- ====================================================================================================
-- Q11 | Memory used by activity and memory configuration
-- ----------------------------------------------------------------------------------------------------
-- Purpose:     Check what the contracted memory buys besides vCPU: peak memory used by activity (mean,
--              minimum and maximum) in each configuration, and the fraction of the contracted memory
--              that this peak represents.
--
-- Description: One row per (activity, memory configuration), with the number of activations. The
--              ::float cast turns the numeric result of AVG over an integer column into a
--              floating-point value, like the other means.
-- ----------------------------------------------------------------------------------------------------
-- Scope:       Executions (we_id 68 to 302) in the AWS Lambda environment. Total of 190 executions.
-- ==== SQL ===========================================================================================
SELECT wa.activity_id, wa.activity_name, pc.conf_id, p.provider_tag, pc.memory_mb,
       COUNT(*) AS activations,
       AVG(se.max_memory_used)::float AS used_mb,
       MIN(se.max_memory_used) AS used_min_mb,
       MAX(se.max_memory_used) AS used_max_mb,
       AVG(se.max_memory_used)::float / pc.memory_mb AS used_fraction
FROM service_execution se
JOIN workflow_activity wa ON wa.activity_id = se.activity_id
JOIN provider_configuration pc ON pc.conf_id = se.provider_conf_id
JOIN provider p ON p.provider_id = pc.provider_id
WHERE p.provider_tag = 'aws_lambda' AND se.we_id BETWEEN 68 AND 302
GROUP BY wa.activity_id, wa.activity_name, pc.conf_id, p.provider_tag, pc.memory_mb
ORDER BY wa.activity_id, pc.conf_id;
