-- Time and cost of each task in each function configuration (section 5), averaged over the executions.
--   task_cost     = duration (s) x memory (GB) x price per GB-second + price per request
--   task_time_cpu = duration without the time spent reading and writing files
SELECT
    sxt.task_id,
    se.activity_id,
    se.provider_conf_id AS conf_id,
    avg(se.duration * 0.001 * se.memory_size / 1024.0 * :gb_second_price + :request_price) AS task_cost,
    avg(se.duration) * 0.001 AS task_time_duration,
    avg(COALESCE(se.init_duration, 0) * 0.001) AS task_time_init,
    avg(se.duration - COALESCE(se.consumed_files_transfer_duration, 0)
                    - COALESCE(se.produced_files_transfer_duration, 0)) * 0.001 AS task_time_cpu,
    avg(se.consumed_files_transfer_duration) * 0.001 AS task_time_read,
    avg(se.produced_files_transfer_duration) * 0.001 AS task_time_write,
    count(*) AS task_count
FROM service_execution se
JOIN vw_service_execution_task sxt ON sxt.se_id = se.se_id
WHERE se.we_id = ANY(:we_ids_fx)
GROUP BY sxt.task_id, se.activity_id, se.provider_conf_id
ORDER BY sxt.task_id, se.activity_id, se.provider_conf_id
