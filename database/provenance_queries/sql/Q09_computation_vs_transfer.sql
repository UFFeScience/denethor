-- ====================================================================================================
-- Q9 | Computation x transfer by activity, with 100 input files
-- ----------------------------------------------------------------------------------------------------
-- Purpose:     Answer where the time reduction of each activity comes from when the function memory is
--              increased: computation or transfer.
--
-- Description: Breaks the activation down into computation (custom statistic timed by each function:
--              tree_duration, subtree_duration, maf_db_creator_duration and
--              maf_db_aggregator_duration), download, upload and remainder, and computes the
--              computation and transfer fractions (ratio of the means) by (activity, memory). The
--              remainder includes the 100 ms pause for I/O synchronization in tree, subtree and
--              creator.
-- ----------------------------------------------------------------------------------------------------
-- Scope:       Executions (we_id 293 to 297) with n = 100 (fourth execution group) in the AWS Lambda
--              environment.
--              Total of 5 executions, one per memory configuration (128 to 2048 MB).
-- ==== SQL ===========================================================================================
-- Fourth execution group, n = 100: executions 293 to 297 on AWS Lambda (128 to 2048 MB).
-- Each function records a single duration statistic of its computation (core of the activity).
SELECT wa.activity_id, wa.activity_name, pc.conf_id, p.provider_tag, pc.memory_mb, COUNT(*) AS activations,
       AVG(se.duration) AS duration_ms,
       AVG(es.value_float) AS compute_ms,
       AVG(se.consumed_files_transfer_duration) AS download_ms,
       AVG(se.produced_files_transfer_duration) AS upload_ms,
       AVG(se.duration - es.value_float - se.consumed_files_transfer_duration - se.produced_files_transfer_duration) AS other_ms,
       AVG(es.value_float) / AVG(se.duration) AS compute_fraction,
       AVG(se.consumed_files_transfer_duration + se.produced_files_transfer_duration) / AVG(se.duration) AS transfer_fraction
FROM service_execution se
JOIN workflow_execution we ON we.we_id = se.we_id
JOIN execution_statistics es ON es.se_id = se.se_id
JOIN statistics s ON s.statistics_id = es.statistics_id
JOIN workflow_activity wa ON wa.activity_id = se.activity_id
JOIN provider_configuration pc ON pc.conf_id = se.provider_conf_id
JOIN provider p ON p.provider_id = pc.provider_id
WHERE s.statistics_name IN ('tree_duration', 'subtree_duration', 'maf_db_creator_duration', 'maf_db_aggregator_duration')
  AND p.provider_tag = 'aws_lambda'
  AND we.we_id IN (293, 294, 295, 296, 297)
GROUP BY wa.activity_id, wa.activity_name, pc.conf_id, p.provider_tag, pc.memory_mb
ORDER BY wa.activity_id, pc.memory_mb;
