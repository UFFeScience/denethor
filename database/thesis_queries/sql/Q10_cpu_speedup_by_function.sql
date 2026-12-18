-- ====================================================================================================
-- Q10 | Speedup of the activation execution time by activity and Lambda function memory
-- ----------------------------------------------------------------------------------------------------
-- Purpose:     See how far the activation execution time of each function decreases with the vCPU that
--              Lambda allocates in proportion to memory.
--
-- Description: Activation execution time = duration - transfers. Speedup relative to 128 MB, on the
--              mean of all activations; large n weigh more because they have more activations (Q10a:
--              by n).
-- ----------------------------------------------------------------------------------------------------
-- Scope:       Executions (we_id 68 to 302) in the AWS Lambda environment. Total of 190 executions.
-- ==== SQL ===========================================================================================
WITH cpu_por_funcao_memoria AS (
    -- mean activation execution time (duration - transfers) by activity and memory configuration.
    SELECT wa.activity_id, wa.activity_name, pc.conf_id, p.provider_tag, pc.memory_mb, COUNT(*) AS activations,
           AVG(se.duration - COALESCE(se.consumed_files_transfer_duration, 0) - COALESCE(se.produced_files_transfer_duration, 0)) AS cpu_ms
    FROM service_execution se
    JOIN workflow_activity wa ON wa.activity_id = se.activity_id
    JOIN provider_configuration pc ON pc.conf_id = se.provider_conf_id
    JOIN provider p ON p.provider_id = pc.provider_id
    WHERE p.provider_tag = 'aws_lambda' AND se.we_id BETWEEN 68 AND 302
    GROUP BY wa.activity_id, wa.activity_name, pc.conf_id, p.provider_tag, pc.memory_mb
)
SELECT cfg.activity_id, cfg.activity_name, cfg.conf_id, cfg.provider_tag, cfg.memory_mb, cfg.activations, cfg.cpu_ms,
       base.cpu_ms / cfg.cpu_ms AS speedup_vs_128
FROM cpu_por_funcao_memoria cfg
JOIN cpu_por_funcao_memoria base ON base.activity_id = cfg.activity_id AND base.memory_mb = 128
ORDER BY cfg.activity_id, cfg.activity_name, cfg.conf_id, cfg.provider_tag, cfg.memory_mb;
