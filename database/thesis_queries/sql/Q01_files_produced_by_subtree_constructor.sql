-- ====================================================================================================
-- Q1 | Files produced by subtree_constructor for the input file ORTHOMCL625
-- ----------------------------------------------------------------------------------------------------
-- Purpose:     Locate the files derived from a specific input: name, size, bucket and creation time.
--
-- Description: Files produced (transfer_type = 'produced') by the activations of subtree_constructor
--              whose name follows the pattern tree_ORTHOMCL625_*.nexus.
-- ----------------------------------------------------------------------------------------------------
-- Scope:       Reference execution (wetag_1745267033712) with n = 5 in the AWS Lambda environment
--              (128 MB).
-- ==== SQL ===========================================================================================
SELECT f.file_name, f.file_size,
       f.file_bucket || '/' || split_part(f.file_path, '/', 1) AS file_bucket,
       se.end_time AS creation_time
FROM workflow_execution we
JOIN service_execution se ON se.we_id = we.we_id
JOIN workflow_activity wa ON wa.activity_id = se.activity_id
JOIN execution_file ef ON ef.se_id = se.se_id
JOIN file f ON f.file_id = ef.file_id
WHERE we.execution_tag = 'wetag_1745267033712'
  AND wa.activity_name = 'subtree_constructor'
  AND ef.transfer_type = 'produced'
  AND f.file_name LIKE 'tree\_ORTHOMCL625\_%.nexus'
ORDER BY f.file_name;
