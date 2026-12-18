-- ====================================================================================================
-- Q5 | Data derivation path of the file ORTHOMCL625
-- ----------------------------------------------------------------------------------------------------
-- Purpose:     Show all the transformations applied to an input file up to the final result.
--
-- Description: Recursive CTE that starts from the input file and, at each level, goes from the file
--              consumed by an activation to the files it produced, up to ten levels; level is the
--              distance to the input.
-- ----------------------------------------------------------------------------------------------------
-- Scope:       Reference execution (wetag_1745267033712) with n = 5 in the AWS Lambda environment
--              (128 MB).
-- ==== SQL ===========================================================================================
WITH RECURSIVE t_derivation AS (
    SELECT DISTINCT v.we_id, v.file_id, v.file_display_name AS file_name,
           NULL::varchar AS consumed_file, NULL::varchar AS activity_name, NULL::timestamptz AS production_time,
           0 AS level
    FROM vw_execution_file_detail v
    WHERE v.execution_tag = 'wetag_1745267033712' AND v.file_name = 'ORTHOMCL625'
    UNION
    SELECT d.we_id, vpro.file_id, vpro.file_display_name, vcon.file_display_name, vpro.activity_name, vpro.end_time,
           d.level + 1
    FROM t_derivation d
    JOIN vw_execution_file_detail vcon ON vcon.we_id = d.we_id AND vcon.file_id = d.file_id
                                      AND vcon.transfer_type = 'consumed'
    JOIN vw_execution_file_detail vpro ON vpro.se_id = vcon.se_id AND vpro.transfer_type = 'produced'
    WHERE d.level < 10
)
SELECT level, consumed_file, file_name AS produced_file, activity_name, production_time
FROM t_derivation
WHERE level > 0
ORDER BY level, produced_file, consumed_file;
