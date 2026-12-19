-- Sequential running time and function cost of each workflow execution, per configuration (section 1).
--   running_time   = sum of the activation durations plus the initialization (cold start) times, in seconds
--   financial_cost = sum of duration (s) x memory (GB) x price per GB-second + price per request
-- The largest values among the executions are the default limits of the instance.
SELECT
    se.we_id,
    se.provider_conf_id AS conf_id,
    sum(se.duration * 0.001 + COALESCE(se.init_duration * 0.001, 0)) AS running_time,
    sum(se.duration * 0.001 * se.memory_size / 1024.0 * :gb_second_price + :request_price) AS financial_cost,
    count(*) AS activation_count
FROM service_execution se
WHERE se.we_id = ANY(:we_ids)
GROUP BY se.we_id, se.provider_conf_id
ORDER BY se.we_id, se.provider_conf_id
