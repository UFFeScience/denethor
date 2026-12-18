-- =====================================================================================================
-- 07) COLUMN vcpu IN provider_configuration, PROPORTIONAL TO MEMORY ON AWS LAMBDA
--     Independent of the other adjustments. Run from this folder:
--         psql -d denethor -v ON_ERROR_STOP=1 -f 07_vcpu_proportional_to_memory.sql
--     Dry run: sed 's/^COMMIT;/ROLLBACK;/' 07_vcpu_proportional_to_memory.sql | \
--              psql -d denethor -v ON_ERROR_STOP=1
--
-- Why: provider_configuration.cpu (integer) was 1 for all six configurations (nominal value of the
-- function catalog). On AWS Lambda the CPU is allocated in proportion to the configured memory, with
-- the equivalent of 1 vCPU at 1,769 MB
-- (docs.aws.amazon.com/lambda/latest/dg/configuration-memory.html); hence 128 MB = 0.072 vCPU,
-- 256 = 0.145, 512 = 0.289, 1024 = 0.579 and 2048 = 1.158. EC2 (t2.micro, vm_configurations) has
-- 1 vCPU and does not change. Motivation: query Q3 lists the parameter combinations and, with
-- cpu = 1 everywhere, only the memory varied.
--
-- What it does (single transformation):
--   a) stores the original values in provider_configuration_original_values (conf_id, vcpu);
--   b) renames the column cpu to vcpu and changes the type from integer to numeric(5,3). The view
--      vw_function_catalog depends on the column and PostgreSQL does not rename or change the type
--      while the view exists, so it is dropped before and recreated after, with the definition of
--      maintenance/database_views.sql (already with vcpu);
--   c) UPDATE vcpu = round(memory_mb / 1769, 3) in the configurations of the provider aws_lambda.
-- Outside the database: maintenance/database_creation.sql, schema.sql and the SQLAlchemy model
-- (src/denethor/core/model/ProviderConfiguration.py) declare vcpu. 01 creates the view with pc.cpu and
-- therefore runs before this script, starting from the dump.
-- It does not affect the instances of the instance generator (they do not read provider_configuration)
-- or the other queries of the thesis (only Q3 displays the column).
-- Idempotent: (a) only inserts if the table of originals is empty; (b) only renames/alters if the
-- column cpu still exists or if the type is still integer; (c) only touches Lambda rows still with
-- vcpu = 1.
-- Requires an exclusive lock on provider_configuration: close open transactions on the table before
-- running (with an "idle in transaction" session holding the table open, the ALTER waits up to the
-- lock_timeout of 15 s and the transaction is undone).
-- Rollback: UPDATE provider_configuration pc SET vcpu = o.vcpu
--           FROM provider_configuration_original_values o WHERE o.conf_id = pc.conf_id;
--           (and, if desired, ALTER COLUMN vcpu TYPE integer / RENAME TO cpu)
-- =====================================================================================================
BEGIN;
SET LOCAL lock_timeout = '15s';

-- (a) originals: creates the table; if it has the column with the old name ("cpu"), renames it.
CREATE TABLE IF NOT EXISTS provider_configuration_original_values (
    conf_id  integer PRIMARY KEY REFERENCES provider_configuration(conf_id),
    vcpu     numeric(5,3) NOT NULL,
    saved_at timestamptz NOT NULL DEFAULT now()
);
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_name = 'provider_configuration_original_values' AND column_name = 'cpu') THEN
        ALTER TABLE provider_configuration_original_values RENAME COLUMN cpu TO vcpu;
    END IF;
END $$;

INSERT INTO provider_configuration_original_values (conf_id, vcpu)
SELECT conf_id, (to_jsonb(pc) ->> 'cpu')::numeric
FROM   provider_configuration pc
WHERE  NOT EXISTS (SELECT 1 FROM provider_configuration_original_values)
  AND  EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_name = 'provider_configuration' AND column_name = 'cpu');

-- (b) renames and changes the type, dropping the dependent view.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_name = 'provider_configuration' AND column_name = 'cpu') THEN
        DROP VIEW IF EXISTS vw_function_catalog;
        ALTER TABLE provider_configuration RENAME COLUMN cpu TO vcpu;
    END IF;
    IF (SELECT data_type FROM information_schema.columns
        WHERE table_name = 'provider_configuration' AND column_name = 'vcpu') = 'integer' THEN
        DROP VIEW IF EXISTS vw_function_catalog;
        ALTER TABLE provider_configuration ALTER COLUMN vcpu TYPE numeric(5,3);
    END IF;
END $$;

-- Recreates the view (same definition as maintenance/database_views.sql); CREATE OR REPLACE makes
-- the step idempotent.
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
             WHEN pr.provider_tag = 'aws_ec2'    THEN 'executor local na instancia (invoker_local)'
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

-- (c) vCPU proportional to memory in the Lambda configurations.
UPDATE provider_configuration pc
SET    vcpu = round(pc.memory_mb / 1769.0, 3)
FROM   provider p
WHERE  p.provider_id = pc.provider_id AND p.provider_tag = 'aws_lambda' AND pc.vcpu = 1;

-- Check: six rows; Lambda 0.072 / 0.145 / 0.289 / 0.579 / 1.158; EC2 1.000; originals 1.000.
SELECT p.provider_name, pc.memory_mb, pc.vcpu, o.vcpu AS vcpu_original
FROM   provider_configuration pc
JOIN   provider p ON p.provider_id = pc.provider_id
LEFT JOIN provider_configuration_original_values o ON o.conf_id = pc.conf_id
ORDER  BY 1, 2;

COMMIT;
