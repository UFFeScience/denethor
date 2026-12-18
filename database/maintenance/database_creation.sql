-- DROP VIEW IF EXISTS vw_file_type;
-- DROP VIEW IF EXISTS vw_service_execution_info_recent;
-- DROP VIEW IF EXISTS vw_service_execution_info;
-- DROP VIEW IF EXISTS vw_task;
-- DROP VIEW IF EXISTS vw_service_execution_task;


-- DROP TABLE IF EXISTS public.execution_statistics;
-- DROP TABLE IF EXISTS public."statistics";
-- DROP TABLE IF EXISTS public.execution_file;
-- DROP TABLE IF EXISTS public."file";
-- DROP TABLE IF EXISTS public.service_execution;
-- DROP TABLE IF EXISTS public.workflow_execution;
-- DROP TABLE IF EXISTS public.workflow_activity;
-- DROP TABLE IF EXISTS public.workflow;
-- DROP TABLE IF EXISTS public.provider_configuration;
-- DROP TABLE IF EXISTS public."provider";




CREATE TABLE provider (
    provider_id SERIAL PRIMARY KEY,
    provider_name VARCHAR NOT NULL,
    provider_tag VARCHAR NOT NULL
);

-- Adding indices for provider table
CREATE INDEX idx_provider_provider_tag ON provider (provider_tag);




CREATE TABLE provider_configuration (
    conf_id SERIAL PRIMARY KEY,
    provider_id INTEGER NOT NULL,
    timeout INTEGER NOT NULL,
    vcpu NUMERIC(5,3) NOT NULL,   -- vCPU (Lambda: memory/1769; adjustment 07)
    memory_mb INTEGER NOT NULL,
    storage_mb INTEGER NOT NULL,
    FOREIGN KEY (provider_id) REFERENCES provider(provider_id)
);

-- Adding indices for provider_configuration table
CREATE INDEX idx_provider_configuration_provider_id ON provider_configuration (provider_id);




CREATE TABLE workflow (
    workflow_id SERIAL PRIMARY KEY,
    workflow_name VARCHAR NOT NULL,
    workflow_description VARCHAR
);

-- Adding indices for workflow table
CREATE INDEX idx_workflow_workflow_name ON workflow (workflow_name);




CREATE TABLE workflow_activity (
    activity_id SERIAL PRIMARY KEY,
    workflow_id INTEGER NOT NULL,
    activity_name VARCHAR NOT NULL,
    activity_description VARCHAR,
    FOREIGN KEY (workflow_id) REFERENCES workflow(workflow_id)
);

-- Adding indices for workflow_activity table
CREATE INDEX idx_workflow_activity_workflow_id ON workflow_activity (workflow_id);




CREATE TABLE workflow_execution (
    we_id SERIAL PRIMARY KEY,
    workflow_id INTEGER NOT NULL,
    execution_tag VARCHAR NOT NULL UNIQUE,
    start_time TIMESTAMP WITH TIME ZONE NOT NULL,
    end_time TIMESTAMP WITH TIME ZONE NOT NULL,
    duration FLOAT NOT NULL,
    input_count INTEGER NOT NULL,
    input_list TEXT,
    runtime_data TEXT,
    info TEXT,
    FOREIGN KEY (workflow_id) REFERENCES workflow(workflow_id)
);

-- Adding indices for workflow_execution table
CREATE INDEX idx_workflow_execution_workflow_id ON workflow_execution (workflow_id);
CREATE INDEX idx_workflow_execution_execution_tag ON workflow_execution (execution_tag);




CREATE TABLE service_execution (
    se_id SERIAL  PRIMARY KEY,
    we_id INTEGER NOT NULL,
    activity_id INTEGER NOT NULL,
    provider_conf_id INTEGER NOT NULL,
    request_id VARCHAR NOT NULL,
    log_stream_name VARCHAR,
    start_time TIMESTAMP WITH TIME ZONE NOT NULL,
    end_time TIMESTAMP WITH TIME ZONE NOT NULL,
    duration FLOAT NOT NULL,
    billed_duration FLOAT,
    init_duration FLOAT,
    memory_size INTEGER,
    max_memory_used INTEGER,
    consumed_files_count INTEGER,
    consumed_files_size INTEGER,
    consumed_files_transfer_duration FLOAT,
    produced_files_count INTEGER,
    produced_files_size INTEGER,
    produced_files_transfer_duration FLOAT,
    error_message VARCHAR,
    FOREIGN KEY (activity_id) REFERENCES workflow_activity(activity_id),
    FOREIGN KEY (we_id) REFERENCES workflow_execution(we_id),
    FOREIGN KEY (provider_conf_id) REFERENCES provider_configuration(conf_id)--,
);

-- Adding indices for service_execution table
CREATE INDEX idx_service_execution_activity_id ON service_execution (activity_id);
CREATE INDEX idx_service_execution_we_id ON service_execution (we_id);
CREATE INDEX idx_service_execution_provider_conf_id ON service_execution (provider_conf_id);
CREATE INDEX idx_service_execution_start_time ON service_execution (start_time);

CREATE TABLE file (
    file_id SERIAL PRIMARY KEY,
    file_name VARCHAR NOT NULL,
    file_bucket VARCHAR,
    file_path VARCHAR,
    file_size FLOAT NOT NULL,
    file_hash_code VARCHAR NOT NULL,
    UNIQUE (file_name, file_bucket, file_path, file_size)
);

-- Adding indices for file table
CREATE INDEX idx_file_file_name ON file (file_name);

-- Adding composite index for file table
CREATE INDEX idx_file_name_bucket_path ON file (file_name, file_bucket, file_path);

-- Temporarily removing the NOT NULL constraint from file_hash_code
ALTER TABLE "file" ALTER COLUMN file_hash_code DROP NOT NULL;




CREATE TABLE execution_file (
    ef_id SERIAL  PRIMARY KEY,
    se_id INTEGER NOT NULL,
    file_id INTEGER NOT NULL,
    transfer_duration FLOAT NOT NULL,
    transfer_type VARCHAR NOT NULL,
    CHECK (transfer_type IN ('consumed', 'produced')),
    FOREIGN KEY (se_id) REFERENCES service_execution(se_id),
    FOREIGN KEY (file_id) REFERENCES file(file_id)
);

-- Adding indices for execution_file table
CREATE INDEX idx_execution_file_se_id ON execution_file (se_id);
CREATE INDEX idx_execution_file_file_id ON execution_file (file_id);
CREATE INDEX idx_execution_file_transfer_type ON execution_file (transfer_type);
CREATE INDEX idx_execution_file_transfer_duration ON execution_file (transfer_duration);

-- Composite index for frequent filtering and joining
CREATE INDEX idx_execution_file_se_id_transfer_type ON execution_file (se_id, transfer_type);




-- Size of an input file as the functions read it, when it differs from file.file_size
-- (the instance generator reads this table; it may be empty)
CREATE TABLE file_original_values (
    file_id INTEGER PRIMARY KEY,
    file_size FLOAT NOT NULL,
    reason TEXT NOT NULL,
    adjusted_at TIMESTAMP NOT NULL DEFAULT now(),
    FOREIGN KEY (file_id) REFERENCES file(file_id)
);




CREATE TABLE statistics (
    statistics_id SERIAL  PRIMARY KEY,
    statistics_name VARCHAR NOT NULL,
    statistics_description VARCHAR NOT NULL
);

-- Adding indices for statistics table
CREATE INDEX idx_statistics_statistics_name ON statistics (statistics_name);




CREATE TABLE execution_statistics (
    es_id SERIAL  PRIMARY KEY,
    se_id INTEGER NOT NULL,
    statistics_id INTEGER NOT NULL,
    value_float FLOAT,
    value_integer INTEGER,
    value_string VARCHAR,
    FOREIGN KEY (se_id) REFERENCES service_execution(se_id),
    FOREIGN KEY (statistics_id) REFERENCES statistics(statistics_id)
);

-- Adding indices for execution_statistics table
CREATE INDEX idx_execution_statistics_se_id ON execution_statistics (se_id);
CREATE INDEX idx_execution_statistics_statistics_id ON execution_statistics (statistics_id);




CREATE TABLE vm_configurations (
    vm_id INTEGER PRIMARY KEY,
    vm_type VARCHAR(50) NOT NULL,
    vcpu INTEGER NOT NULL,
    cpu_slowdown DECIMAL(7, 5) NOT NULL,
    cost DECIMAL(18, 10) NOT NULL,
    storage INTEGER NOT NULL,
    bandwidth INTEGER NOT NULL
);

-- Adding indices for vm_configurations table
CREATE INDEX idx_vm_configurations_vm_type ON vm_configurations (vm_type);

-- On-demand prices in sa-east-1, in USD per second (price per hour / 3600)
INSERT INTO vm_configurations (vm_id, vm_type, vcpu, cpu_slowdown, cost, storage, bandwidth)
VALUES
    (1, 't2.micro',     1, 1,       0.0000051667, 8192,  1250),
    (2, 't2.medium',    2, 0.5,     0.0000206667, 8192,  1250),
    (3, 't2.xlarge',    4, 0.25,    0.0000826667, 8192,  5000),
    (4, 't2.2xlarge',   8, 0.125,   0.0001653333, 8192,  5000),
    (5, 'm6i.8xlarge', 32, 0.03125, 0.0006800000, 8192, 12500);




CREATE TABLE bucket_ranges (
    bucket_range_id INTEGER PRIMARY KEY,
    size1_gb BIGINT NOT NULL,
    size2_gb BIGINT NOT NULL,
    cost_per_gb DECIMAL(10, 4) NOT NULL
);

-- Adding indices for bucket_ranges table
CREATE INDEX idx_bucket_ranges_size1_size2 ON bucket_ranges (size1_gb, size2_gb);

-- Inserting the data into the new table
INSERT INTO bucket_ranges (bucket_range_id, size1_gb, size2_gb, cost_per_gb)
VALUES
    (1, 0, 50*1024, 0.0405),
    (2, 50*1024, 450*1024, 0.039),
    (3, 450*1024, 99999999999999, 0.037);




-- INSERT INTO provider_configuration (provider_id, timeout, vcpu, memory_mb, storage_mb)
-- VALUES (1, 30, 1, 128, 512);

-- INSERT INTO provider_configuration (provider_id, timeout, vcpu, memory_mb, storage_mb)
-- VALUES (1, 45, 1, 256, 512);

-- INSERT INTO provider_configuration (provider_id, timeout, vcpu, memory_mb, storage_mb)
-- VALUES (1, 300, 1, 512, 512);

-- INSERT INTO provider_configuration (provider_id, timeout, vcpu, memory_mb, storage_mb)
-- VALUES (1, 300, 1, 1024, 512);

-- INSERT INTO provider_configuration (provider_id, timeout, vcpu, memory_mb, storage_mb)
-- VALUES (1, 300, 1, 2048, 512);

-- update service_execution se set configuration_id = case 
-- 			when se.activity_id = 1 then 1
-- 			when se.activity_id = 2 then 2
-- 			when se.activity_id = 3 then 3
-- 			when se.activity_id = 4 then 1
-- 		end ;