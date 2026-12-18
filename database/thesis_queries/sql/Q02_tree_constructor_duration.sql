-- ====================================================================================================
-- Q2 | Duration of each tree_constructor activation in the reference execution
-- ----------------------------------------------------------------------------------------------------
-- Purpose:     Check whether any activation took longer than expected or ended in error, comparing the
--              activations of the same function within one execution (one graph).
--
-- Description: One row per activation, in start order, with the consumed file, the environment, the
--              memory, the duration and the error indication (non-null error_message).
-- ----------------------------------------------------------------------------------------------------
-- Scope:       Reference execution (wetag_1745267033712) with n = 5 in the AWS Lambda environment
--              (128 MB).
-- ==== SQL ===========================================================================================
SELECT we.execution_tag, f.file_name AS input_file, p.provider_name AS environment,
       pc.memory_mb, se.duration AS duration,
       CASE WHEN se.error_message IS NULL THEN 0 ELSE 1 END AS errors
FROM workflow_execution we
JOIN service_execution se ON se.we_id = we.we_id
JOIN workflow_activity wa ON wa.activity_id = se.activity_id
JOIN provider_configuration pc ON pc.conf_id = se.provider_conf_id
JOIN provider p ON p.provider_id = pc.provider_id
JOIN execution_file ef ON ef.se_id = se.se_id AND ef.transfer_type = 'consumed'
JOIN file f ON f.file_id = ef.file_id
WHERE we.execution_tag = 'wetag_1745267033712'
  AND wa.activity_name = 'tree_constructor'
ORDER BY se.start_time;
