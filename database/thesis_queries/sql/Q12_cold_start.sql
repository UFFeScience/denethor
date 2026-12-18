-- ====================================================================================================
-- Q12 | Cold starts by activity, memory configuration and input size
-- ----------------------------------------------------------------------------------------------------
-- Purpose:     Measure how much the initialization of a new container (cold start) weighs: fraction of
--              cold activations, mean initialization duration, its weight in the activation that
--              suffered it and its weight in the total time of the set of activations that the
--              function runs in each workflow execution (n activations in the first three functions,
--              one in the aggregator). init_duration only exists when the platform created a new
--              container; duration is the total time of the activation (processing, transfer and the
--              rest).
--
-- Description: One row per (activity, memory configuration, n). The time sums are exposed so that the
--              aggregation by activity and by n, done outside the database, is a ratio of sums.
-- ----------------------------------------------------------------------------------------------------
-- Scope:       Executions (we_id 68 to 302) in the AWS Lambda environment. Total of 190 executions.
-- ==== SQL ===========================================================================================
SELECT wa.activity_id, wa.activity_name, pc.conf_id, p.provider_tag, pc.memory_mb, we.input_count AS n,
       COUNT(*) AS activations,
       COUNT(se.init_duration) AS cold_starts,
       COUNT(se.init_duration)::float / COUNT(*) AS cold_fraction,
       AVG(se.init_duration)::float AS init_ms,
       AVG(CASE WHEN se.init_duration IS NOT NULL THEN se.init_duration / (se.init_duration + se.duration) END)::float AS init_share_when_cold,
       SUM(COALESCE(se.init_duration, 0))::float AS init_total_ms,
       SUM(se.duration + COALESCE(se.init_duration, 0))::float AS group_total_ms
FROM service_execution se
JOIN workflow_execution we ON we.we_id = se.we_id
JOIN workflow_activity wa ON wa.activity_id = se.activity_id
JOIN provider_configuration pc ON pc.conf_id = se.provider_conf_id
JOIN provider p ON p.provider_id = pc.provider_id
WHERE p.provider_tag = 'aws_lambda' AND se.we_id BETWEEN 68 AND 302
GROUP BY wa.activity_id, wa.activity_name, pc.conf_id, p.provider_tag, pc.memory_mb, we.input_count
ORDER BY wa.activity_id, pc.conf_id, we.input_count;
