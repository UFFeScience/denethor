-- ====================================================================================================
-- Custom statistics by activity and value type
-- ----------------------------------------------------------------------------------------------------
-- Purpose:     List which custom statistics each activity records and with what value type.
--
-- Description: Count by (activity, statistic) and by type (float, integer, string).
-- ----------------------------------------------------------------------------------------------------
-- Scope:       Executions with activations (the whole database) in the AWS Lambda and EC2
--              environments.
--              Total of 259 executions (the one with we_id 57, a test, has no statistics).
-- ==== SQL ===========================================================================================
SELECT wa.activity_id, wa.activity_name, s.statistics_id, s.statistics_name, s.statistics_description,
       COUNT(*) AS n, COUNT(es.value_float) AS n_float, COUNT(es.value_integer) AS n_integer, COUNT(es.value_string) AS n_string
FROM execution_statistics es
JOIN statistics s ON s.statistics_id = es.statistics_id
JOIN service_execution se ON se.se_id = es.se_id
JOIN workflow_activity wa ON wa.activity_id = se.activity_id
GROUP BY wa.activity_id, wa.activity_name, s.statistics_id, s.statistics_name, s.statistics_description
ORDER BY wa.activity_id, wa.activity_name, s.statistics_id, s.statistics_name;
