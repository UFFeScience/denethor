-- Views of the provenance database. Run after database_creation.sql.

-- vw_file_type: dynamic files (produced by an activation) and static files (only consumed).
CREATE OR REPLACE VIEW vw_file_type AS
    SELECT distinct
        ef.se_id,
        ef.file_id,
        'dynamic' AS file_type
    FROM execution_file ef
    WHERE ef.transfer_type = 'produced'
    UNION
    SELECT distinct
        ef.se_id,
        ef.file_id,
        'static' AS file_type
    FROM execution_file ef
    WHERE ef.transfer_type = 'consumed'
    AND ef.file_id NOT IN (
        SELECT ef2.file_id
        FROM execution_file ef2
        WHERE ef2.transfer_type = 'produced'
);



-- vw_service_execution_files_agg: for each activation and transfer type, the first file id, the number of files
-- and the list of file ids in ascending order. vw_task and vw_service_execution_task are built on it.
CREATE OR REPLACE VIEW vw_service_execution_files_agg AS ( 
    SELECT 
        se.se_id,
        se.activity_id,
        ef.transfer_type,
        COALESCE(MIN(ef.file_id),0) AS first_id,
        COUNT(ef.file_id) AS file_count,
        COALESCE(STRING_AGG(ef.file_id::VARCHAR, ',' ORDER BY ef.file_id), 'None') AS  file_list
    FROM service_execution se
    LEFT OUTER JOIN execution_file ef ON ef.se_id = se.se_id
    GROUP BY se.se_id, se.activity_id, ef.transfer_type
    ORDER BY se.se_id
);


-- vw_task: the distinct tasks. A task is an activity applied to one set of input files that produces one set of
-- output files; every activation with the same activity, input list and output list is an execution of the same
-- task. task_id is the smallest se_id of the group and execution_count the number of activations in it.
CREATE OR REPLACE VIEW vw_task AS
    SELECT 
        min(t1.se_id) as task_id,
        t1.activity_id as activity_id,
        count(*) as execution_count,
        1 as task_type,
        t1.file_count as input_count,
        t2.file_count as output_count,
        t1.file_list as input_list,
        t2.file_list as output_list
    FROM vw_service_execution_files_agg t1
    LEFT OUTER JOIN vw_service_execution_files_agg t2 ON t1.se_id = t2.se_id
    WHERE t1.transfer_type = 'consumed' AND t2.transfer_type = 'produced'
    GROUP BY t1.activity_id,
             input_count,
             output_count,
             input_list,
             output_list			
    ORDER BY task_id
;

-- vw_service_execution_task: the task of each activation (se_id -> task_id).
CREATE OR REPLACE VIEW vw_service_execution_task AS
    SELECT
        t1.se_id,
        ta.task_id
    FROM vw_task ta
    LEFT OUTER JOIN vw_service_execution_files_agg t1 ON t1.activity_id = ta.activity_id AND t1.file_list = ta.input_list
    LEFT OUTER JOIN vw_service_execution_files_agg t2 ON t2.activity_id = ta.activity_id AND t2.file_list = ta.output_list
    WHERE t1.se_id = t2.se_id
    ORDER BY t1.se_id
;

-- vw_file: the file table with a display name. For the dictionaries mafdb_<sha256>.json the display name keeps
-- only the first 8 hexadecimal digits of the hash (unique among the 240 dictionaries of the database); the other
-- files keep their name. Presentation only: the identity is still file_id and the complete file_name.
CREATE OR REPLACE VIEW vw_file AS
    SELECT f.*,
           CASE WHEN f.file_name LIKE 'mafdb\_%.json'
                THEN 'mafdb_' || substr(f.file_name, 7, 8) || '.json'
                ELSE f.file_name
           END AS file_display_name
    FROM file f;

-- vw_execution_file_detail: one row per (activation, file, transfer type), with the file, the activation, the
-- activity, the workflow execution and the provider already resolved. It simplifies the queries at file level
-- (query Q5 reads it). file_display_name comes from vw_file.
CREATE OR REPLACE VIEW vw_execution_file_detail AS
    SELECT
        ef.ef_id,
        ef.se_id,
        se.we_id,
        we.execution_tag,
        wa.activity_id,
        wa.activity_name,
        pr.provider_tag,
        pr.provider_name,
        pc.memory_mb AS provider_memory_mb,
        ef.transfer_type,
        ef.transfer_duration,
        f.file_id,
        f.file_name,
        f.file_bucket,
        f.file_path,
        f.file_size,
        se.start_time,
        se.end_time,
        f.file_display_name
    FROM execution_file ef
    JOIN vw_file f ON f.file_id = ef.file_id
    JOIN service_execution se ON se.se_id = ef.se_id
    JOIN workflow_execution we ON we.we_id = se.we_id
    JOIN workflow_activity wa ON wa.activity_id = se.activity_id
    JOIN provider_configuration pc ON pc.conf_id = se.provider_conf_id
    JOIN provider pr ON pr.provider_id = pc.provider_id;

-- vw_function_catalog: the "Function Catalog" of the Denethor architecture, derived from what the database already
-- records (activity x provider configuration used by at least one activation) and from the deployment conventions
-- (scripts/aws/lambda/deploy_lambda_function.sh): function name = <activity>_<memory> on AWS Lambda, handler =
-- <activity>.handler, log group = /aws/lambda/<function>. It holds neither credentials nor the region (they stay
-- in .env). Derived, with no ingestion of its own.
CREATE OR REPLACE VIEW vw_function_catalog AS
    SELECT
        wa.activity_id,
        wa.activity_name,
        pr.provider_id,
        pr.provider_tag,
        pr.provider_name,
        pc.conf_id,
        pc.memory_mb,
        pc.timeout AS timeout_s,
        pc.vcpu,
        pc.storage_mb,
        CASE WHEN pr.provider_tag = 'aws_lambda' THEN wa.activity_name || '_' || pc.memory_mb ELSE wa.activity_name END AS function_name,
        wa.activity_name || '.handler' AS handler,
        CASE WHEN pr.provider_tag = 'aws_lambda' THEN '/aws/lambda/' || wa.activity_name || '_' || pc.memory_mb ELSE NULL END AS log_group,
        CASE WHEN pr.provider_tag = 'aws_lambda' THEN 'sdk (boto3 lambda.invoke, RequestResponse)'
             WHEN pr.provider_tag = 'aws_ec2'    THEN 'local executor on the instance (invoker_local)'
             ELSE 'invoker_local' END AS invocation,
        COUNT(se.se_id) AS activations,
        MIN(se.start_time) AS first_activation,
        MAX(se.start_time) AS last_activation
    FROM workflow_activity wa
    JOIN service_execution se ON se.activity_id = wa.activity_id
    JOIN provider_configuration pc ON pc.conf_id = se.provider_conf_id
    JOIN provider pr ON pr.provider_id = pc.provider_id
    GROUP BY wa.activity_id, wa.activity_name, pr.provider_id, pr.provider_tag, pr.provider_name,
             pc.conf_id, pc.memory_mb, pc.timeout, pc.vcpu, pc.storage_mb;

