-- Tasks of the instance (section 2): the activations of the function executions, one row per task.
-- vm_cpu_time is the computation time the activity measured in the VM executions, in seconds; the
-- statistics that hold it are named in :cpu_statistics.
WITH task_of AS MATERIALIZED (
    SELECT se.se_id, se.we_id, sxt.task_id
    FROM service_execution se
    JOIN vw_service_execution_task sxt ON sxt.se_id = se.se_id
    WHERE se.we_id = ANY(:we_ids_fx) OR se.we_id = ANY(:we_ids_vm)
),
vm_cpu AS (
    SELECT
        t.task_id,
        avg(es.value_float) * 0.001 AS vm_cpu_time
    FROM task_of t
    JOIN execution_statistics es ON es.se_id = t.se_id
    JOIN statistics st ON st.statistics_id = es.statistics_id
    WHERE t.we_id = ANY(:we_ids_vm)
      AND st.statistics_name = ANY(:cpu_statistics)
    GROUP BY t.task_id
),
fx_task AS (
    SELECT DISTINCT task_id
    FROM task_of
    WHERE we_id = ANY(:we_ids_fx)
)
SELECT
    ta.task_id,
    ta.activity_id,
    ta.task_type,
    vm.vm_cpu_time,
    ta.input_count,
    ta.input_list,
    ta.output_count,
    ta.output_list
FROM vw_task ta
JOIN fx_task fx ON fx.task_id = ta.task_id
LEFT JOIN vm_cpu vm ON vm.task_id = ta.task_id
ORDER BY ta.activity_id, ta.task_id
