-- Workflow executions given to the generator, with the provider that ran them and their input set.
-- An execution that used more than one provider comes back in more than one row.
-- info is null unless the execution was marked as having a problem (failed, not imported, incomplete import).
SELECT
    we.we_id,
    we.execution_tag,
    we.input_count,
    we.input_list,
    we.info,
    pr.provider_tag,
    count(*) AS activation_count
FROM workflow_execution we
JOIN service_execution se ON se.we_id = we.we_id
JOIN provider_configuration pc ON pc.conf_id = se.provider_conf_id
JOIN provider pr ON pr.provider_id = pc.provider_id
WHERE we.we_id = ANY(:we_ids)
GROUP BY we.we_id, we.execution_tag, we.input_count, we.input_list, we.info, pr.provider_tag
ORDER BY we.we_id, pr.provider_tag
