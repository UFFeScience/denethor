--
-- Schema of the Denethor provenance database in its final state
--
-- Generated with pg_dump 16 (--schema-only --no-owner --no-privileges) from the database restored from
-- backup_29-06-2025/pg_dump_29_06_2025.backup with the adjustments 01, 02, 03, 05, 06, 07, 08, 09, 10, 11 and
-- 12 of adjustments/ applied, and then maintenance/database_procs.sql loaded (it creates the procedure). DDL only,
-- no data. The only lines removed from the pg_dump text are \restrict and \unrestrict, whose key is random at
-- every run.
--
-- Content: 14 tables, 7 views, 11 sequences and 1 procedure.
--   Provenance model (10): provider, provider_configuration, workflow, workflow_activity,
--     workflow_execution, service_execution, file, execution_file, statistics, execution_statistics.
--   Parameters of the instance generator (2): vm_configurations (the VM panel) and bucket_ranges (the
--     storage price ranges).
--   file_original_values: the size of the input files as the functions read them (adjustment 03).
--   file_metrics: the transfer measurements of the utility in src/file_metrics.
--   delete_execution_data(p_execution_tag): the procedure of maintenance/database_procs.sql, loaded after the
--     adjustments (it belongs to none of them). It deletes the rows of one execution in execution_file,
--     execution_statistics, service_execution and workflow_execution, so that its logs can be imported again.
-- The quarantine tables, the tables of original values, the control columns that the other adjustments
-- create and three convenience views are dropped by adjustment 11. Adjustment 07 replaces
-- provider_configuration.cpu (integer) with vcpu numeric(5,3).
-- Adjustment 12 translates into English the text values that the other adjustments wrote in Portuguese.
--
-- The views:
--
--   vw_service_execution_files_agg   Per (se_id, transfer_type): the number of files and
--                                    string_agg(file_id ORDER BY file_id). The ascending order of
--                                    the input and output lists of the instances comes from here.
--   vw_task                          The identity of a task: min(se_id) grouped by
--                                    (activity_id, input_list, output_list).
--   vw_service_execution_task        se_id -> task_id (the way back from the grouping).
--   vw_file_type                     Dynamic files (produced by an activation) and static files
--                                    (only consumed).
--   vw_function_catalog              The derived Function Catalog: activity x configuration used,
--                                    function name, handler, log group, form of invocation.
--   vw_file                          The file table with a display name (for the mafdb
--                                    dictionaries, the first 8 hexadecimal digits of the hash
--                                    that forms the name).
--   vw_execution_file_detail         One row per (activation, file, transfer type), with the
--                                    activity, the execution and the provider resolved.
--
-- To apply it to an empty database: psql -d NEW_DATABASE -f schema.sql
--

--
-- PostgreSQL database dump
--


-- Dumped from database version 16.16 (Ubuntu 16.16-1.pgdg22.04+1)
-- Dumped by pg_dump version 16.16 (Ubuntu 16.16-1.pgdg22.04+1)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: delete_execution_data(character varying); Type: PROCEDURE; Schema: public; Owner: -
--

CREATE PROCEDURE public.delete_execution_data(IN p_execution_tag character varying)
    LANGUAGE plpgsql
    AS $$
DECLARE
    v_deleted_count INT;
BEGIN
    
    -- Example call:
    -- CALL delete_execution_data('wetag_xxxxxxxxxxxxx');
    
    -- Delete from the execution_file table
    DELETE FROM execution_file
    WHERE
        se_id IN (
            SELECT se_id
            FROM
                service_execution se
                JOIN workflow_execution we ON se.we_id = we.we_id
            WHERE
                execution_tag = p_execution_tag
        );
    GET DIAGNOSTICS v_deleted_count = ROW_COUNT;
    RAISE NOTICE 'Deleted % rows from execution_file', v_deleted_count;

    -- Delete from the execution_statistics table
    DELETE FROM execution_statistics
    WHERE
        se_id IN (
            SELECT se_id
            FROM
                service_execution se
                JOIN workflow_execution we ON se.we_id = we.we_id
            WHERE
                execution_tag = p_execution_tag
        );
    GET DIAGNOSTICS v_deleted_count = ROW_COUNT;
    RAISE NOTICE 'Deleted % rows from execution_statistics', v_deleted_count;

    -- Delete from the service_execution table
    DELETE FROM service_execution
    WHERE
        se_id IN (
            SELECT se_id
            FROM
                service_execution se
                JOIN workflow_execution we ON se.we_id = we.we_id
            WHERE
                execution_tag = p_execution_tag
        );
    GET DIAGNOSTICS v_deleted_count = ROW_COUNT;
    RAISE NOTICE 'Deleted % rows from service_execution', v_deleted_count;

    -- Delete from the workflow_execution table
    DELETE FROM workflow_execution
    WHERE
        execution_tag = p_execution_tag;
    GET DIAGNOSTICS v_deleted_count = ROW_COUNT;
    RAISE NOTICE 'Deleted % rows from workflow_execution', v_deleted_count;
END;
$$;


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: bucket_ranges; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.bucket_ranges (
    bucket_range_id integer NOT NULL,
    size1_gb bigint NOT NULL,
    size2_gb bigint NOT NULL,
    cost_per_gb numeric(10,4) NOT NULL
);


--
-- Name: execution_file; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.execution_file (
    ef_id integer NOT NULL,
    se_id integer NOT NULL,
    file_id integer NOT NULL,
    transfer_duration double precision NOT NULL,
    transfer_type character varying NOT NULL,
    CONSTRAINT execution_file_transfer_type_check CHECK (((transfer_type)::text = ANY (ARRAY[('consumed'::character varying)::text, ('produced'::character varying)::text])))
);


--
-- Name: execution_file_ef_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.execution_file_ef_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: execution_file_ef_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.execution_file_ef_id_seq OWNED BY public.execution_file.ef_id;


--
-- Name: execution_statistics; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.execution_statistics (
    es_id integer NOT NULL,
    se_id integer NOT NULL,
    statistics_id integer NOT NULL,
    value_float double precision,
    value_integer integer,
    value_string character varying
);


--
-- Name: execution_statistics_es_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.execution_statistics_es_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: execution_statistics_es_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.execution_statistics_es_id_seq OWNED BY public.execution_statistics.es_id;


--
-- Name: file; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.file (
    file_id integer NOT NULL,
    file_name character varying NOT NULL,
    file_bucket character varying,
    file_path character varying,
    file_size double precision NOT NULL,
    file_hash_code character varying NOT NULL
);


--
-- Name: file_file_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.file_file_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: file_file_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.file_file_id_seq OWNED BY public.file.file_id;


--
-- Name: file_metrics; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.file_metrics (
    id integer NOT NULL,
    tag character varying(255) NOT NULL,
    file_name character varying(255) NOT NULL,
    file_size double precision NOT NULL,
    duration_ms double precision NOT NULL,
    metric_type character varying(10) NOT NULL,
    created_at timestamp without time zone DEFAULT CURRENT_TIMESTAMP,
    normalized_duration_ms double precision,
    CONSTRAINT file_metrics_metric_type_check CHECK (((metric_type)::text = ANY (ARRAY[('download'::character varying)::text, ('upload'::character varying)::text])))
);


--
-- Name: file_metrics_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.file_metrics_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: file_metrics_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.file_metrics_id_seq OWNED BY public.file_metrics.id;


--
-- Name: file_original_values; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.file_original_values (
    file_id integer NOT NULL,
    file_size double precision NOT NULL,
    reason text NOT NULL,
    adjusted_at timestamp without time zone DEFAULT now() NOT NULL
);


--
-- Name: provider; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.provider (
    provider_id integer NOT NULL,
    provider_name character varying NOT NULL,
    provider_tag character varying NOT NULL
);


--
-- Name: provider_configuration; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.provider_configuration (
    conf_id integer NOT NULL,
    provider_id integer NOT NULL,
    timeout integer NOT NULL,
    vcpu numeric(5,3) NOT NULL,
    memory_mb integer NOT NULL,
    storage_mb integer NOT NULL
);


--
-- Name: provider_configuration_conf_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.provider_configuration_conf_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: provider_configuration_conf_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.provider_configuration_conf_id_seq OWNED BY public.provider_configuration.conf_id;


--
-- Name: provider_provider_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.provider_provider_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: provider_provider_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.provider_provider_id_seq OWNED BY public.provider.provider_id;


--
-- Name: service_execution; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.service_execution (
    se_id integer NOT NULL,
    we_id integer NOT NULL,
    activity_id integer NOT NULL,
    provider_conf_id integer NOT NULL,
    request_id character varying NOT NULL,
    log_stream_name character varying,
    start_time timestamp with time zone NOT NULL,
    end_time timestamp with time zone NOT NULL,
    duration double precision NOT NULL,
    billed_duration double precision,
    init_duration double precision,
    memory_size integer,
    max_memory_used integer,
    consumed_files_count integer,
    consumed_files_size integer,
    consumed_files_transfer_duration double precision,
    produced_files_count integer,
    produced_files_size integer,
    produced_files_transfer_duration double precision,
    error_message character varying
);


--
-- Name: service_execution_se_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.service_execution_se_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: service_execution_se_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.service_execution_se_id_seq OWNED BY public.service_execution.se_id;


--
-- Name: statistics; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.statistics (
    statistics_id integer NOT NULL,
    statistics_name character varying NOT NULL,
    statistics_description character varying NOT NULL
);


--
-- Name: statistics_statistics_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.statistics_statistics_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: statistics_statistics_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.statistics_statistics_id_seq OWNED BY public.statistics.statistics_id;


--
-- Name: vm_configurations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.vm_configurations (
    vm_id integer NOT NULL,
    vm_type character varying(50) NOT NULL,
    vcpu integer NOT NULL,
    cpu_slowdown numeric(7,5) NOT NULL,
    cost numeric(18,10) NOT NULL,
    storage integer NOT NULL,
    bandwidth integer NOT NULL
);


--
-- Name: vw_file; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.vw_file AS
 SELECT file_id,
    file_name,
    file_bucket,
    file_path,
    file_size,
    file_hash_code,
        CASE
            WHEN ((file_name)::text ~~ 'mafdb\_%.json'::text) THEN ((('mafdb_'::text || substr((file_name)::text, 7, 8)) || '.json'::text))::character varying
            ELSE file_name
        END AS file_display_name
   FROM public.file f;


--
-- Name: workflow_activity; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.workflow_activity (
    activity_id integer NOT NULL,
    workflow_id integer NOT NULL,
    activity_name character varying NOT NULL,
    activity_description character varying
);


--
-- Name: workflow_execution; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.workflow_execution (
    we_id integer NOT NULL,
    workflow_id integer NOT NULL,
    execution_tag character varying NOT NULL,
    start_time timestamp with time zone NOT NULL,
    end_time timestamp with time zone NOT NULL,
    duration double precision NOT NULL,
    input_count integer NOT NULL,
    input_list text,
    runtime_data text,
    info text
);


--
-- Name: vw_execution_file_detail; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.vw_execution_file_detail AS
 SELECT ef.ef_id,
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
   FROM ((((((public.execution_file ef
     JOIN public.vw_file f ON ((f.file_id = ef.file_id)))
     JOIN public.service_execution se ON ((se.se_id = ef.se_id)))
     JOIN public.workflow_execution we ON ((we.we_id = se.we_id)))
     JOIN public.workflow_activity wa ON ((wa.activity_id = se.activity_id)))
     JOIN public.provider_configuration pc ON ((pc.conf_id = se.provider_conf_id)))
     JOIN public.provider pr ON ((pr.provider_id = pc.provider_id)));


--
-- Name: vw_file_type; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.vw_file_type AS
 SELECT DISTINCT ef.se_id,
    ef.file_id,
    'dynamic'::text AS file_type
   FROM public.execution_file ef
  WHERE ((ef.transfer_type)::text = 'produced'::text)
UNION
 SELECT DISTINCT ef.se_id,
    ef.file_id,
    'static'::text AS file_type
   FROM public.execution_file ef
  WHERE (((ef.transfer_type)::text = 'consumed'::text) AND (NOT (ef.file_id IN ( SELECT ef2.file_id
           FROM public.execution_file ef2
          WHERE ((ef2.transfer_type)::text = 'produced'::text)))));


--
-- Name: vw_function_catalog; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.vw_function_catalog AS
 SELECT wa.activity_id,
    wa.activity_name,
    pr.provider_id,
    pr.provider_tag,
    pr.provider_name,
    pc.conf_id,
    pc.memory_mb,
    pc.timeout AS timeout_s,
    pc.vcpu,
    pc.storage_mb,
        CASE
            WHEN ((pr.provider_tag)::text = 'aws_lambda'::text) THEN ((((wa.activity_name)::text || '_'::text) || pc.memory_mb))::character varying
            ELSE wa.activity_name
        END AS function_name,
    ((wa.activity_name)::text || '.handler'::text) AS handler,
        CASE
            WHEN ((pr.provider_tag)::text = 'aws_lambda'::text) THEN ((('/aws/lambda/'::text || (wa.activity_name)::text) || '_'::text) || pc.memory_mb)
            ELSE NULL::text
        END AS log_group,
        CASE
            WHEN ((pr.provider_tag)::text = 'aws_lambda'::text) THEN 'sdk (boto3 lambda.invoke, RequestResponse)'::text
            WHEN ((pr.provider_tag)::text = 'aws_ec2'::text) THEN 'local executor on the instance (invoker_local)'::text
            ELSE 'invoker_local'::text
        END AS invocation,
    count(se.se_id) AS activations,
    min(se.start_time) AS first_activation,
    max(se.start_time) AS last_activation
   FROM (((public.workflow_activity wa
     JOIN public.service_execution se ON ((se.activity_id = wa.activity_id)))
     JOIN public.provider_configuration pc ON ((pc.conf_id = se.provider_conf_id)))
     JOIN public.provider pr ON ((pr.provider_id = pc.provider_id)))
  GROUP BY wa.activity_id, wa.activity_name, pr.provider_id, pr.provider_tag, pr.provider_name, pc.conf_id, pc.memory_mb, pc.timeout, pc.vcpu, pc.storage_mb;


--
-- Name: vw_service_execution_files_agg; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.vw_service_execution_files_agg AS
 SELECT se.se_id,
    se.activity_id,
    ef.transfer_type,
    COALESCE(min(ef.file_id), 0) AS first_id,
    count(ef.file_id) AS file_count,
    COALESCE(string_agg(((ef.file_id)::character varying)::text, ','::text ORDER BY ef.file_id), 'None'::text) AS file_list
   FROM (public.service_execution se
     LEFT JOIN public.execution_file ef ON ((ef.se_id = se.se_id)))
  GROUP BY se.se_id, se.activity_id, ef.transfer_type
  ORDER BY se.se_id;


--
-- Name: vw_task; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.vw_task AS
 SELECT min(t1.se_id) AS task_id,
    t1.activity_id,
    count(*) AS execution_count,
    1 AS task_type,
    t1.file_count AS input_count,
    t2.file_count AS output_count,
    t1.file_list AS input_list,
    t2.file_list AS output_list
   FROM (public.vw_service_execution_files_agg t1
     LEFT JOIN public.vw_service_execution_files_agg t2 ON ((t1.se_id = t2.se_id)))
  WHERE (((t1.transfer_type)::text = 'consumed'::text) AND ((t2.transfer_type)::text = 'produced'::text))
  GROUP BY t1.activity_id, t1.file_count, t2.file_count, t1.file_list, t2.file_list
  ORDER BY (min(t1.se_id));


--
-- Name: vw_service_execution_task; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.vw_service_execution_task AS
 SELECT t1.se_id,
    ta.task_id
   FROM ((public.vw_task ta
     LEFT JOIN public.vw_service_execution_files_agg t1 ON (((t1.activity_id = ta.activity_id) AND (t1.file_list = ta.input_list))))
     LEFT JOIN public.vw_service_execution_files_agg t2 ON (((t2.activity_id = ta.activity_id) AND (t2.file_list = ta.output_list))))
  WHERE (t1.se_id = t2.se_id)
  ORDER BY t1.se_id;


--
-- Name: workflow; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.workflow (
    workflow_id integer NOT NULL,
    workflow_name character varying NOT NULL,
    workflow_description character varying
);


--
-- Name: workflow_activity_activity_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.workflow_activity_activity_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: workflow_activity_activity_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.workflow_activity_activity_id_seq OWNED BY public.workflow_activity.activity_id;


--
-- Name: workflow_execution_we_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.workflow_execution_we_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: workflow_execution_we_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.workflow_execution_we_id_seq OWNED BY public.workflow_execution.we_id;


--
-- Name: workflow_workflow_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.workflow_workflow_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: workflow_workflow_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.workflow_workflow_id_seq OWNED BY public.workflow.workflow_id;


--
-- Name: execution_file ef_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.execution_file ALTER COLUMN ef_id SET DEFAULT nextval('public.execution_file_ef_id_seq'::regclass);


--
-- Name: execution_statistics es_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.execution_statistics ALTER COLUMN es_id SET DEFAULT nextval('public.execution_statistics_es_id_seq'::regclass);


--
-- Name: file file_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.file ALTER COLUMN file_id SET DEFAULT nextval('public.file_file_id_seq'::regclass);


--
-- Name: file_metrics id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.file_metrics ALTER COLUMN id SET DEFAULT nextval('public.file_metrics_id_seq'::regclass);


--
-- Name: provider provider_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.provider ALTER COLUMN provider_id SET DEFAULT nextval('public.provider_provider_id_seq'::regclass);


--
-- Name: provider_configuration conf_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.provider_configuration ALTER COLUMN conf_id SET DEFAULT nextval('public.provider_configuration_conf_id_seq'::regclass);


--
-- Name: service_execution se_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.service_execution ALTER COLUMN se_id SET DEFAULT nextval('public.service_execution_se_id_seq'::regclass);


--
-- Name: statistics statistics_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.statistics ALTER COLUMN statistics_id SET DEFAULT nextval('public.statistics_statistics_id_seq'::regclass);


--
-- Name: workflow workflow_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow ALTER COLUMN workflow_id SET DEFAULT nextval('public.workflow_workflow_id_seq'::regclass);


--
-- Name: workflow_activity activity_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_activity ALTER COLUMN activity_id SET DEFAULT nextval('public.workflow_activity_activity_id_seq'::regclass);


--
-- Name: workflow_execution we_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_execution ALTER COLUMN we_id SET DEFAULT nextval('public.workflow_execution_we_id_seq'::regclass);


--
-- Name: bucket_ranges bucket_ranges_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bucket_ranges
    ADD CONSTRAINT bucket_ranges_pkey PRIMARY KEY (bucket_range_id);


--
-- Name: execution_file execution_file_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.execution_file
    ADD CONSTRAINT execution_file_pkey PRIMARY KEY (ef_id);


--
-- Name: execution_statistics execution_statistics_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.execution_statistics
    ADD CONSTRAINT execution_statistics_pkey PRIMARY KEY (es_id);


--
-- Name: file file_file_name_file_bucket_file_path_file_size_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.file
    ADD CONSTRAINT file_file_name_file_bucket_file_path_file_size_key UNIQUE (file_name, file_bucket, file_path, file_size);


--
-- Name: file_metrics file_metrics_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.file_metrics
    ADD CONSTRAINT file_metrics_pkey PRIMARY KEY (id);


--
-- Name: file_original_values file_original_values_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.file_original_values
    ADD CONSTRAINT file_original_values_pkey PRIMARY KEY (file_id);


--
-- Name: file file_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.file
    ADD CONSTRAINT file_pkey PRIMARY KEY (file_id);


--
-- Name: provider_configuration provider_configuration_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.provider_configuration
    ADD CONSTRAINT provider_configuration_pkey PRIMARY KEY (conf_id);


--
-- Name: provider provider_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.provider
    ADD CONSTRAINT provider_pkey PRIMARY KEY (provider_id);


--
-- Name: service_execution service_execution_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.service_execution
    ADD CONSTRAINT service_execution_pkey PRIMARY KEY (se_id);


--
-- Name: statistics statistics_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.statistics
    ADD CONSTRAINT statistics_pkey PRIMARY KEY (statistics_id);


--
-- Name: workflow_execution unique_execution_tag; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_execution
    ADD CONSTRAINT unique_execution_tag UNIQUE (execution_tag);


--
-- Name: file_metrics unique_tag_file_name_metric_type; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.file_metrics
    ADD CONSTRAINT unique_tag_file_name_metric_type UNIQUE (tag, file_name, metric_type);


--
-- Name: vm_configurations vm_configurations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.vm_configurations
    ADD CONSTRAINT vm_configurations_pkey PRIMARY KEY (vm_id);


--
-- Name: workflow_activity workflow_activity_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_activity
    ADD CONSTRAINT workflow_activity_pkey PRIMARY KEY (activity_id);


--
-- Name: workflow_execution workflow_execution_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_execution
    ADD CONSTRAINT workflow_execution_pkey PRIMARY KEY (we_id);


--
-- Name: workflow workflow_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow
    ADD CONSTRAINT workflow_pkey PRIMARY KEY (workflow_id);


--
-- Name: idx_bucket_ranges_size1_size2; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_bucket_ranges_size1_size2 ON public.bucket_ranges USING btree (size1_gb, size2_gb);


--
-- Name: idx_execution_file_file_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_execution_file_file_id ON public.execution_file USING btree (file_id);


--
-- Name: idx_execution_file_se_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_execution_file_se_id ON public.execution_file USING btree (se_id);


--
-- Name: idx_execution_file_se_id_transfer_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_execution_file_se_id_transfer_type ON public.execution_file USING btree (se_id, transfer_type);


--
-- Name: idx_execution_file_transfer_duration; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_execution_file_transfer_duration ON public.execution_file USING btree (transfer_duration);


--
-- Name: idx_execution_file_transfer_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_execution_file_transfer_type ON public.execution_file USING btree (transfer_type);


--
-- Name: idx_execution_statistics_se_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_execution_statistics_se_id ON public.execution_statistics USING btree (se_id);


--
-- Name: idx_execution_statistics_statistics_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_execution_statistics_statistics_id ON public.execution_statistics USING btree (statistics_id);


--
-- Name: idx_file_file_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_file_file_name ON public.file USING btree (file_name);


--
-- Name: idx_file_metrics_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_file_metrics_created_at ON public.file_metrics USING btree (created_at);


--
-- Name: idx_file_metrics_duration_ms; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_file_metrics_duration_ms ON public.file_metrics USING btree (duration_ms);


--
-- Name: idx_file_metrics_file_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_file_metrics_file_name ON public.file_metrics USING btree (file_name);


--
-- Name: idx_file_metrics_file_size; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_file_metrics_file_size ON public.file_metrics USING btree (file_size);


--
-- Name: idx_file_metrics_metric_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_file_metrics_metric_type ON public.file_metrics USING btree (metric_type);


--
-- Name: idx_file_metrics_normalized_duration_ms; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_file_metrics_normalized_duration_ms ON public.file_metrics USING btree (normalized_duration_ms);


--
-- Name: idx_file_metrics_tag; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_file_metrics_tag ON public.file_metrics USING btree (tag);


--
-- Name: idx_file_name_bucket_path; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_file_name_bucket_path ON public.file USING btree (file_name, file_bucket, file_path);


--
-- Name: idx_provider_configuration_provider_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_provider_configuration_provider_id ON public.provider_configuration USING btree (provider_id);


--
-- Name: idx_provider_provider_tag; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_provider_provider_tag ON public.provider USING btree (provider_tag);


--
-- Name: idx_service_execution_activity_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_service_execution_activity_id ON public.service_execution USING btree (activity_id);


--
-- Name: idx_service_execution_provider_conf_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_service_execution_provider_conf_id ON public.service_execution USING btree (provider_conf_id);


--
-- Name: idx_service_execution_start_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_service_execution_start_time ON public.service_execution USING btree (start_time);


--
-- Name: idx_service_execution_we_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_service_execution_we_id ON public.service_execution USING btree (we_id);


--
-- Name: idx_statistics_statistics_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_statistics_statistics_name ON public.statistics USING btree (statistics_name);


--
-- Name: idx_vm_configurations_vm_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_vm_configurations_vm_type ON public.vm_configurations USING btree (vm_type);


--
-- Name: idx_workflow_activity_workflow_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_workflow_activity_workflow_id ON public.workflow_activity USING btree (workflow_id);


--
-- Name: idx_workflow_execution_execution_tag; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_workflow_execution_execution_tag ON public.workflow_execution USING btree (execution_tag);


--
-- Name: idx_workflow_execution_workflow_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_workflow_execution_workflow_id ON public.workflow_execution USING btree (workflow_id);


--
-- Name: idx_workflow_workflow_name; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_workflow_workflow_name ON public.workflow USING btree (workflow_name);


--
-- Name: execution_file execution_file_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.execution_file
    ADD CONSTRAINT execution_file_file_id_fkey FOREIGN KEY (file_id) REFERENCES public.file(file_id);


--
-- Name: execution_file execution_file_se_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.execution_file
    ADD CONSTRAINT execution_file_se_id_fkey FOREIGN KEY (se_id) REFERENCES public.service_execution(se_id);


--
-- Name: execution_statistics execution_statistics_se_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.execution_statistics
    ADD CONSTRAINT execution_statistics_se_id_fkey FOREIGN KEY (se_id) REFERENCES public.service_execution(se_id);


--
-- Name: execution_statistics execution_statistics_statistics_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.execution_statistics
    ADD CONSTRAINT execution_statistics_statistics_id_fkey FOREIGN KEY (statistics_id) REFERENCES public.statistics(statistics_id);


--
-- Name: file_original_values file_original_values_file_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.file_original_values
    ADD CONSTRAINT file_original_values_file_id_fkey FOREIGN KEY (file_id) REFERENCES public.file(file_id);


--
-- Name: provider_configuration provider_configuration_provider_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.provider_configuration
    ADD CONSTRAINT provider_configuration_provider_id_fkey FOREIGN KEY (provider_id) REFERENCES public.provider(provider_id);


--
-- Name: service_execution service_execution_activity_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.service_execution
    ADD CONSTRAINT service_execution_activity_id_fkey FOREIGN KEY (activity_id) REFERENCES public.workflow_activity(activity_id);


--
-- Name: service_execution service_execution_provider_conf_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.service_execution
    ADD CONSTRAINT service_execution_provider_conf_id_fkey FOREIGN KEY (provider_conf_id) REFERENCES public.provider_configuration(conf_id);


--
-- Name: service_execution service_execution_we_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.service_execution
    ADD CONSTRAINT service_execution_we_id_fkey FOREIGN KEY (we_id) REFERENCES public.workflow_execution(we_id);


--
-- Name: workflow_activity workflow_activity_workflow_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_activity
    ADD CONSTRAINT workflow_activity_workflow_id_fkey FOREIGN KEY (workflow_id) REFERENCES public.workflow(workflow_id);


--
-- Name: workflow_execution workflow_execution_workflow_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.workflow_execution
    ADD CONSTRAINT workflow_execution_workflow_id_fkey FOREIGN KEY (workflow_id) REFERENCES public.workflow(workflow_id);


--
-- PostgreSQL database dump complete
--


