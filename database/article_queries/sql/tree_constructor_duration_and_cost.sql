-- ====================================================================================================
-- Mean duration and cost of the tree_constructor task executions in each execution environment
-- ----------------------------------------------------------------------------------------------------
-- Purpose:     Estimate, for each provider configuration, the mean duration of a tree_constructor
--              task execution and, on AWS Lambda, what one million such executions cost.
--
-- Description: Query Q4 of ../../thesis_queries/sql/ without the vCPU column and the total row, plus a
--              cost column. The cost of an execution is its duration in seconds times the memory in GB
--              times the AWS Lambda price per GB-second (USD 0.0000166667), plus the price of the
--              request (USD 0.0000002). The AWS EC2 row has no cost: the memory size is recorded only
--              for AWS Lambda executions, and a VM is billed by the time it stays allocated, not by
--              execution. The ORDER BY clause is the only addition to the listing in the article.
-- ----------------------------------------------------------------------------------------------------
-- Scope:       Executions with we_id 68 to 302, on AWS Lambda and AWS EC2, with task executions started
--              in the three months before the last one recorded (2025-03-09 to 2025-06-09, a window
--              that holds them all). 228 workflow executions in total.
-- ==== SQL ===========================================================================================
SELECT p.provider_name, pc.memory_mb,
       COUNT(*)         AS task_executions,
       AVG(se.duration) AS avg_duration_ms,
       AVG(se.duration / 1000 * se.memory_size / 1024
           * 0.0000166667 + 0.0000002) * 1e6
                        AS usd_per_million
FROM service_execution se
JOIN workflow_activity wa
  ON wa.activity_id = se.activity_id
JOIN provider_configuration pc
  ON pc.conf_id = se.provider_conf_id
JOIN provider p ON p.provider_id = pc.provider_id
WHERE wa.activity_name = 'tree_constructor'
  AND se.we_id BETWEEN 68 AND 302
  AND se.start_time >= (SELECT MAX(start_time)
        FROM service_execution) - INTERVAL '3 months'
GROUP BY p.provider_name, pc.memory_mb
ORDER BY p.provider_name DESC, pc.memory_mb;
