-- ====================================================================================================
-- Q8 | Mean activation duration of each activity by environment, with 100 input files
-- ----------------------------------------------------------------------------------------------------
-- Purpose:     Compare the four activities across providers and memory configurations (Lambda 128 to
--              2048 MB, EC2) with the input size fixed.
--
-- Description: Mean, standard deviation and transfer by (activity, provider, memory).
-- ----------------------------------------------------------------------------------------------------
-- Scope:       Executions (we_id 293 to 297 and 302) with n = 100 (fourth execution group) in the AWS
--              Lambda and EC2 environments.
--              Total of 6 executions, one per environment (Lambda 128 to 2048 MB and EC2).
-- ==== SQL ===========================================================================================
-- Fourth execution group, n = 100: executions 293 to 297 on AWS Lambda (128 to 2048 MB), 302 on EC2.
SELECT wa.activity_id, wa.activity_name, pc.conf_id, p.provider_tag, pc.memory_mb,
       COUNT(*) AS activations, COUNT(DISTINCT se.we_id) AS executions,
       AVG(se.duration) AS duration_ms, STDDEV_SAMP(se.duration) AS duration_sd_ms,
       AVG(se.consumed_files_transfer_duration + se.produced_files_transfer_duration) AS transfer_ms
FROM service_execution se
JOIN workflow_execution we ON we.we_id = se.we_id
JOIN workflow_activity wa ON wa.activity_id = se.activity_id
JOIN provider_configuration pc ON pc.conf_id = se.provider_conf_id
JOIN provider p ON p.provider_id = pc.provider_id
WHERE we.we_id IN (293, 294, 295, 296, 297, 302)
GROUP BY wa.activity_id, wa.activity_name, pc.conf_id, p.provider_tag, pc.memory_mb
ORDER BY wa.activity_id, wa.activity_name, pc.conf_id, p.provider_tag, pc.memory_mb;
