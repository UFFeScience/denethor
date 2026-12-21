# Denethor

**Run scientific workflows on AWS Lambda, Amazon EC2 or your own machine, capture their provenance and performance data, export it as W3C PROV, and turn real executions into scheduling instances for hybrid VM–serverless research.**

[![License: GPL v3+](https://img.shields.io/badge/License-GPLv3%2B-blue.svg)](LICENSE)
![Python 3.10](https://img.shields.io/badge/python-3.10-blue)
![AWS Lambda](https://img.shields.io/badge/AWS-Lambda-orange)
![Amazon EC2](https://img.shields.io/badge/AWS-EC2-orange)
![PostgreSQL](https://img.shields.io/badge/provenance-PostgreSQL-336791)

Denethor is developed by the [UFF eScience group](https://github.com/UFFeScience) at the Instituto de Computação, Universidade Federal Fluminense (Brazil).

| To… | Open |
| --- | --- |
| Reproduce the published results without an AWS account | [Reproducing the published results](#reproducing-the-published-results) |
| Run the example workflow | [Quick start](#quick-start-run-the-workflow-locally), [AWS Lambda](#running-on-aws-lambda), [Amazon EC2](#running-on-amazon-ec2) |
| Describe your own workflow | [Configuration](#configuration) |
| Capture and query provenance | [Capturing provenance](#capturing-provenance), [database/README.md](database/README.md) |
| Export provenance as W3C PROV | [Exporting provenance](#exporting-provenance-as-w3c-prov) |
| Generate scheduling instances | [Generating scheduling instances](#generating-scheduling-instances), [instance file format](docs/instance_file_format.md) |
| Cite Denethor | [Citation](#citation) |
| See what changed since V1.0 | [CHANGELOG.md](CHANGELOG.md) |

---

## Table of contents

- [Overview](#overview)
- [Key features](#key-features)
- [Terms](#terms)
- [The example workflow](#the-example-workflow)
- [Repository structure](#repository-structure)
- [Requirements](#requirements)
- [Installation](#installation)
- [Quick start: run the workflow locally](#quick-start-run-the-workflow-locally)
- [Reproducing the published results](#reproducing-the-published-results)
- [Configuration](#configuration)
- [Running on AWS Lambda](#running-on-aws-lambda)
- [Running on Amazon EC2](#running-on-amazon-ec2)
- [Capturing provenance](#capturing-provenance)
- [Exporting provenance as W3C PROV](#exporting-provenance-as-w3c-prov)
- [Generating scheduling instances](#generating-scheduling-instances)
- [The file_metrics utility](#the-file_metrics-utility)
- [Experiment data in this repository](#experiment-data-in-this-repository)
- [Tests](#tests)
- [Further documentation](#further-documentation)
- [Known limitations](#known-limitations)
- [Support](#support)
- [Academic context](#academic-context)
- [Citation](#citation)
- [License](#license)

---

## Overview

Choosing where each task of a scientific workflow should run (a serverless function with a given memory size, or a virtual machine) requires real measurements of time and cost. Denethor covers that whole cycle:

1. **Execute** each activity of a workflow on a chosen provider: an AWS Lambda function configuration (128 MB to 2048 MB), an EC2 virtual machine, or the local machine. The same handler code runs on all three.
2. **Record** what happened during every invocation: duration, billed duration, cold-start time, memory used, and every file read or written, with its size and transfer time.
3. **Import** those records into a relational provenance database (PostgreSQL).
4. **Export** the provenance of a file, an activation or a whole workflow execution as a W3C PROV document (PROV-N, PROV-JSON, PROV-XML, or a DOT/SVG graph).
5. **Generate instance files** from the database: the workflow DAG, a time × cost matrix per configuration, VM characteristics and storage pricing. Scheduling models and heuristics read these files directly.

```mermaid
flowchart LR
    CONF["conf/workflow_spec.json + env.properties"] --> EXEC["Workflow executor"]
    EXEC -->|aws_lambda| LAMBDA["AWS Lambda functions"]
    EXEC -->|"aws_ec2 / local"| PY["Python handlers on a VM or local machine"]
    LAMBDA --> CW["CloudWatch Logs"]
    PY --> LOGS["Local log files"]
    EXEC --> META["run_metadata_*.json"]
    CW --> PROV["Provenance importer"]
    LOGS --> PROV
    META --> PROV
    PROV --> DB[("PostgreSQL provenance DB")]
    DB --> EXP["Provenance exporter"]
    EXP --> PROVDOC["W3C PROV documents"]
    DB --> GEN["Instance generator"]
    GEN --> INST["Instance files"]
    INST --> VAL["Validator"]
```

The repository deliberately keeps related parts together, because each one feeds the next:

| Part | Purpose | Main paths |
| --- | --- | --- |
| Denethor core | Workflow execution, provenance capture, provenance export, instance generation from real executions | `src/denethor/`, `src/run_on_aws_lambda.py`, `src/run_on_aws_ec2.py`, `src/run_locally.py`, `src/import_provenance.py`, `src/export_provenance.py`, `src/generate_instances.py` |
| Provenance database | Schema, maintenance scripts, the published database and the evaluation queries | `database/` |
| Example workflow | A phylogenetic analysis used as workload and metric source | `src/lambda/`, `conf/workflow_spec.json` |
| file_metrics | Measures S3 upload/download times | `src/file_metrics/` |

## Key features

- **One handler, three providers.** Activities are plain Python modules with a `handler(event, context)` function. They are deployed as Lambda functions, or imported and called directly on a VM or locally.
- **Two execution strategies.** `for_each_input` invokes the activity once per input item (parallel fan-out); `for_all_inputs` invokes it once for the whole set (aggregation).
- **Parameter sweeps.** A single run executes the workflow for several input sets and several memory sizes, and records every execution in a `run_metadata_<timestamp>.json` file.
- **A single workflow specification.** `conf/workflow_spec.json` declares the workflow, its activities, the statistics to extract from the logs and the provider configurations.
- **Log-based provenance.** Activities write structured log records. The statistics to extract are declared in the specification, so you can capture a new metric by logging it and declaring it, without changing the importer.
- **Relational provenance model** with views for analysis and a procedure to delete a single execution.
- **W3C PROV export** of the derivation path of a file, of one activation or of a workflow execution, in PROV-N, PROV-JSON, PROV-XML, DOT or SVG.
- **Instance generation** from the workflow executions recorded in the database.
- **Deployment scripts** for the IAM role, Lambda layers and functions (one per memory configuration) and EC2 instances.

## Terms

The article that describes this release names the parts of Denethor by their role in the architecture; this repository and its database use the names below. In this release those parts are library modules and scripts, not separate services.

| In this repository | In the article | In the database and the code |
| --- | --- | --- |
| **Activity:** a step of the workflow | task; activity | `workflow_activity`; `activities` in `conf/workflow_spec.json` |
| **Activation:** one execution of an activity (on AWS Lambda, one function invocation) | activation | `service_execution` (`se_id`) |
| **Workflow execution:** one run of the whole workflow, for one input set and one memory size | workflow execution | `workflow_execution` (`we_id`, execution tag `wetag_<ms>`) |
| **Task**, in scheduling instances only: an activity with its input and output files, a node of the DAG | not used in this sense | view `vw_task` |
| **Provider configuration:** the memory, vCPU, timeout and storage an activation runs with | Function Catalog | `provider_configuration`; `providers` in `conf/workflow_spec.json`; view `vw_function_catalog` |
| **Run scripts and workflow executor** | Broker | `src/run_on_aws_lambda.py`, `src/run_on_aws_ec2.py`, `src/run_locally.py`, `src/denethor/executor/` |
| **Views and evaluation queries** | API | `database/maintenance/database_views.sql`, `database/provenance_queries/` |
| **Example workflow** | PhyloTreeMiner | `src/lambda/`; `resources/data/instance_files/phylotreeminer/` |

## The example workflow

The bundled workflow is PhyloTreeMiner ([Moraes et al., 2025](https://doi.org/10.5753/jidm.2025.4361)): it builds phylogenetic trees from protein sequences and mines them for shared subtrees. Here it has four activities, chained through named runtime parameters (`input_files → tree_files → subtree_files → intermediate_mafdb_files → final_mafdb_file`):

| # | Activity | What it does | Strategy |
| --- | --- | --- | --- |
| 1 | `tree_constructor` | Validates the FASTA sequences (removing duplicates when needed), aligns them with ClustalW and builds a Neighbor-Joining tree from an identity distance matrix (Biopython). | `for_each_input` |
| 2 | `subtree_constructor` | Extracts every subtree with more than one leaf from each tree. | `for_each_input` |
| 3 | `maf_database_creator` | Compares subtrees from different trees, counting shared leaves, and writes a partial MAF database (subtree pair frequency matrix). | `for_each_input` |
| 4 | `maf_database_aggregator` | Merges the partial MAF databases into the final one and reports the maximum MAF value. | `for_all_inputs` |

**Input data:** `resources/data/full_dataset/` holds 201 FASTA files of protein sequences named after OrthoMCL ortholog groups (`ORTHOMCL1`, `ORTHOMCL256`, …), about 800 KB in total. Trees are written in Nexus format by default (Newick is also supported through `data_format` in `conf/env.properties`). The trees and subtrees produced from the 201 files are in `resources/data/tree_files/` and `resources/data/subtree_files/`, and the 240 MAF databases of the published executions (`mafdb_<sha256>.json`) in `resources/data/mafdb_files/`. Git keeps the files of `resources/data/` byte for byte (`.gitattributes`): their SHA-256 is in the database and in `database/file_hashes.csv`.

## Repository structure

```text
denethor/
├── conf/                        # Workflow specification and environment configuration
├── database/                    # Schema, maintenance and adjustment scripts, database dumps, evaluation queries
├── docs/                        # Detailed guides (reproduction, Lambda deployment, instance file format, …) and the schema diagram
├── resources/
│   ├── data/
│   │   ├── full_dataset/        # 201 protein FASTA files (workflow input)
│   │   ├── tree_files/          # Trees built from the 201 files
│   │   ├── subtree_files/       # Subtrees extracted from those trees
│   │   ├── mafdb_files/         # The 240 MAF databases of the published executions
│   │   └── instance_files/      # Scheduling instances generated from the recorded executions
│   ├── libs/                    # ClustalW 2.1 binaries (Linux x86-64 and Windows), with origin and license
│   └── logs/                    # Execution logs and run metadata (aws_lambda, aws_ec2, local)
├── scripts/
│   ├── aws/                     # Environment loading, IAM, Lambda layers/functions, EC2 management
│   ├── reproduce.sh             # Reproduction of the published results without AWS
│   └── verify_import_from_logs.sh  # Import of the archived logs compared with the dump of 2025-06-29
├── src/
│   ├── denethor/                # Core library
│   │   ├── core/                # Data model, repositories, services, DB connection, logger
│   │   ├── executor/            # Workflow executor, execution manager, Lambda/local/EC2 invokers
│   │   ├── provenance/          # Log retrieval, parsing and provenance import
│   │   ├── exporter/            # W3C PROV export
│   │   ├── instance_generator/  # Scheduling instances from the provenance database
│   │   ├── monitor/             # Execution monitoring
│   │   └── utils/               # AWS, file and general helpers, workflow specification reader
│   ├── lambda/                  # Activity handlers of the example workflow
│   ├── file_metrics/            # S3 transfer-time measurement utility
│   ├── run_on_aws_lambda.py
│   ├── run_on_aws_ec2.py
│   ├── run_locally.py
│   ├── import_provenance.py
│   ├── export_provenance.py
│   └── generate_instances.py
├── tests/                       # Test suite (pytest)
├── CHANGELOG.md                 # What changed in each release
├── CITATION.cff                 # How to cite Denethor
├── LICENSE                      # GNU General Public License, version 3
├── requirements.txt             # Dependencies for the orchestrating machine
└── requirements_aws.txt         # Minimal set packaged into the Lambda base layer
```

> **Repository size:** the working tree is about 3.7 GB, of which 3.5 GB are the execution logs under `resources/logs/`. `--depth 1` skips the history but still downloads them; [Installation](#installation) shows how to clone without that folder.

## Requirements

- **Operating system:** Linux. The scripts were written on Ubuntu 22.04; EC2 instances use Amazon Linux. A ClustalW binary for Windows is also included.
- **Python 3.10.** The Lambda functions use the `python3.10` runtime, the published Lambda executions ran on it, and the pinned Biopython 1.81 targets it. The EC2 scripts (`scripts/aws/ec2/`) install Python 3.11 on the instance instead: Amazon Linux 2023 does not package Python 3.10 (its system Python is 3.9, and it packages 3.11 to 3.14).
- **ClustalW 2.1:** bundled in `resources/libs/`.
- **Python packages** (`requirements.txt`): Biopython 1.81, DendroPy 4.6.1, boto3, SQLAlchemy, psycopg2, paramiko, python-dotenv, prov (with its XML support) and pytest. Only the first two are pinned. This release was tested with boto3 1.34.156, SQLAlchemy 2.0.32, psycopg2 2.9.9, paramiko 3.5.1, python-dotenv 1.0.1, prov 3.2.3 (with lxml 5.3.0) and pytest 9.2.0, on Python 3.10.12 and PostgreSQL 16.16.
- **For cloud runs:** an AWS account and the AWS CLI v2, with access to S3, Lambda, CloudWatch Logs and IAM (EC2 optional).
- **For provenance:** a PostgreSQL server. Restoring the published database dumps requires PostgreSQL 16 or newer.

## Installation

```bash
git clone --depth 1 https://github.com/UFFeScience/denethor.git
cd denethor

python3.10 -m venv .venv
source .venv/bin/activate

pip install -r requirements.txt
chmod +x resources/libs/clustalw-2.1-linux/clustalw2
```

Note: `psycopg2` is compiled from source. If the install fails, either install the PostgreSQL headers (`sudo apt-get install libpq-dev python3-dev`) or install `psycopg2-binary` instead.

**Cloning without the logs.** The 3.5 GB of `resources/logs/` are needed only to import the archived runs again (`src/import_provenance.py --offline`, `scripts/verify_import_from_logs.sh`) and to repeat the input sets of an archived run (`--inputs-from resources/logs/...`). The tests, `scripts/reproduce.sh`, local runs, the provenance exporter and the instance generator do not read them. To leave the folder out, which gives a working tree of about 170 MB, replace the first two commands above by:

```bash
git clone --depth 1 --filter=blob:none --sparse https://github.com/UFFeScience/denethor.git
cd denethor
git sparse-checkout set --no-cone '/*' '!/resources/logs/'
```

This was tested with git 2.34. Keep `--no-cone`: git 2.34 does not have the option and stores it as one more pattern, which does no harm, and the versions in which cone mode is the default need it for these two patterns. To download the logs later, run `git sparse-checkout disable`.

## Quick start: run the workflow locally

No AWS account or database is needed for a local run.

1. Install the project as described in [Installation](#installation).
2. From the repository root, print the plan of a run without executing anything:

   ```bash
   python src/run_locally.py --dry-run
   ```

3. Run it (by default, one execution on the first 2 input files, with 1024 MB):

   ```bash
   python src/run_locally.py
   ```

   To repeat the input sets of an earlier run, give its run metadata file (this one is an archived run, so it needs `resources/logs/`):

   ```bash
   python src/run_locally.py --inputs-from resources/logs/aws_lambda/run_metadata_2025-06-06T16_28_00UTC.json
   ```

   To choose the input files yourself, name them:

   ```bash
   python src/run_locally.py --inputs ORTHOMCL1,ORTHOMCL256
   ```

   The options are described in [6. Run the workflow](#6-run-the-workflow).

**Outputs:**

| Location | Content |
| --- | --- |
| `.tmp/tree`, `.tmp/subtree`, `.tmp/mafdb` | Trees, subtrees and MAF databases |
| `resources/logs/local/log_wetag_<ms>_<activity>.log` | Structured log of each activity |
| `resources/logs/local/run_metadata_<timestamp>.json` | Parameters, runtime data and errors of every execution in the run |

Each workflow execution gets an execution tag `wetag_<start-time-in-ms>`, which links its logs, metadata and provenance records. Git ignores `.tmp/` and what a run adds to `resources/logs/local/`.

A local run is not imported into the provenance database ([Known limitations](#known-limitations)). To see provenance, queries and scheduling instances without an AWS account, go on to [Reproducing the published results](#reproducing-the-published-results), which uses the database of the published executions. To capture the provenance of your own runs, see [Running on AWS Lambda](#running-on-aws-lambda) or [Running on Amazon EC2](#running-on-amazon-ec2), and then [Capturing provenance](#capturing-provenance).

## Reproducing the published results

The provenance database of the published evaluation is in `database/final_state/`: 267 workflow executions of the example workflow on AWS Lambda and Amazon EC2, 259 of them with activations (23,672 in all). One command restores it and checks the results against it, with no AWS account:

```bash
scripts/reproduce.sh
```

The script (1) restores the database into a new one, (2) runs the 15 queries of `database/provenance_queries/` and `database/article_queries/` and compares each result with its saved output, (3) exports the derivation path of an input file as PROV-N and compares it with the saved document, and (4) generates a scheduling instance and compares it with the published one. It needs PostgreSQL 16 or newer and the [installation](#installation) above, and takes about one minute. [docs/reproducing.md](docs/reproducing.md) gives the options, the expected output and the same steps by hand.

The queries, their outputs and timings are described in [database/provenance_queries/README.md](database/provenance_queries/README.md) and [database/article_queries/README.md](database/article_queries/README.md); the database, its execution groups and the CSV export in [database/README.md](database/README.md).

**Measured and estimated durations.** Part of the durations in the final state are estimates, set by the rules that [database/adjustments/README.md](database/adjustments/README.md) describes in the sections "The subtree cache in `maf_database_creator`" and "The transfer in EC2 executions":

- the input transfer of `maf_database_creator` on AWS Lambda, recorded as zero because the subtrees were packaged with the function, is the mean download time of the size range of each file in `file_metrics`, added to the transfer, the duration and the billed duration of the activation (before the dump in execution groups 1 to 3, by adjustment 02 in group 4);
- the transfers of the 38 executions on Amazon EC2, which read and wrote the disk of the instance, are the mean of the same file and transfer type in the Lambda executions, added to the duration of each activation (adjustment 06);
- `workflow_execution.duration` of the 228 executions of groups 1 to 4 is the measured wall-clock time plus these additions (adjustment 05).

The other durations are as measured, and the measured values of what the adjustments change are kept in the dump of 2025-06-29 (for groups 1 to 3, in `service_execution.original_values`). The difference can be large: `tree_constructor` on EC2 has a mean duration of 268.79 ms, of which 144.07 ms without transfers, and query Q7 gives 5,852.6 s for the EC2 execution with n = 100 (`we_id` 302), whose measured wall-clock time was 151.5 s.

## Configuration

### Files in `conf/`

| File | Purpose |
| --- | --- |
| `workflow_spec.json` | The workflow specification: the workflow name and description, the ordered list of activities to execute, the provider statistics to capture, and the providers with their configurations (see below). |
| `env.properties` | INI-style settings. `[denethor]`: log directory and file-name patterns. `[bucket]`: S3 bucket name and the key (folder) of each activity's data. `[aws_lambda]`, `[aws_ec2]`, `[local]`: data format, working directories, ClustalW path and log output type for each provider. |

### Workflow specification

`conf/workflow_spec.json` has four sections:

| Section | Content |
| --- | --- |
| `workflow` | Name and description of the workflow, as stored in the provenance database. |
| `activities` | The activities to execute, in order (fields below). |
| `statistics` | The provider metrics to capture from the `REPORT` log line (duration, billed duration, memory size, maximum memory used, init duration). |
| `providers` | Providers and their configurations (memory, vCPU, timeout, ephemeral storage). |

Each entry of `activities` describes one activity:

| Field | Meaning |
| --- | --- |
| `activity` | Name of the handler module in `src/lambda/` and base name of the Lambda function. |
| `description` | Description of the activity, as stored in the provenance database. |
| `provider` | `aws_lambda`, `aws_ec2` or `local`. |
| `memory` | Lambda memory in MB. The executor invokes the function `<activity>_<memory>`, e.g. `tree_constructor_128`. |
| `strategy` | `for_each_input` or `for_all_inputs`. |
| `data_params.input_files_path` / `input_files_list` | First step only: where the input files are and which ones to use. |
| `data_params.param_in` / `param_out` | Runtime keys consumed and produced. The `param_out` of one step is the `param_in` of the next. |
| `statistics` | The domain statistics that the activity writes to its log: `log_key` (the key in the log line), `attribute` (where the value is stored), `type` (`string`, `integer` or `float`) and `description`. |
| `active` | Optional; set to `false` to skip the step. |

Each entry of the top-level `statistics` has the same `log_key`, `attribute` and `type` fields. Each entry of `providers` has a `provider_name`, a `provider_tag` (`aws_lambda`, `aws_ec2` or `local`) and a list of `configurations`:

| Field | Meaning |
| --- | --- |
| `memory_mb` | Memory of the configuration, in MB. |
| `vcpu` | vCPUs of the configuration. For AWS Lambda it is the share that corresponds to the memory size (one vCPU at 1,769 MB). |
| `timeout` | Maximum execution time, in seconds (`0` where it does not apply). |
| `storage_mb` | Ephemeral storage (AWS Lambda) or disk (Amazon EC2), in MB. |

The run scripts overwrite `provider`, `memory` and `input_files_list` at runtime with the values of each sweep. The run metadata files keep the layout of the archived ones, so runs recorded with earlier configurations can still be imported.

### Environment variables (`.env`)

The shell scripts and the database connection read a `.env` file in the repository root. It is already listed in `.gitignore`; never commit it. A template:

```bash
# Paths and runtime
DENETHOR_PATH=/path/to/denethor
PYTHON_VERSION=3.10
PYTHON_RUNTIME=python3.10
SLEEP_DURATION=5

# AWS account and region
AWS_ACCOUNT_ID=123456789012
AWS_ACCESS_KEY_ID=your-access-key-id
AWS_SECRET_ACCESS_KEY=your-secret-access-key
AWS_REGION=sa-east-1

# Lambda (bash arrays, read by the deployment scripts)
LAMBDA_FUNCTION_NAMES=(tree_constructor subtree_constructor maf_database_creator maf_database_aggregator)
LAMBDA_DEFAULT_TIMEOUTS=(900 900 900 900)
LAMBDA_DEFAULT_MEMORY=(128 128 128 128)
LAMBDA_MEMORY_SIZES=(128 256 512 1024 2048)
BASE_LAYER_NAME=base_layer
DENETHOR_LAYER_NAME=denethor_layer
LAMBDA_S3_ACCESS_ROLE=Lambda_S3_access_role

# S3
DENETHOR_S3_BUCKET=your-denethor-bucket
DENETHOR_S3_FULL_DATASET=data/full_dataset

# PostgreSQL provenance database
DENETHOR_DB_HOST=localhost
DENETHOR_DB_PORT=5432
DENETHOR_DB_DATABASE=denethor
DENETHOR_DB_USER=postgres
DENETHOR_DB_PASSWORD=your-password

# EC2
KEY_NAME=denethor-key
KEY_PATH=/path/to/denethor-key.pem
EC2_INSTANCE_ID=i-0123456789abcdef0
EC2_INSTANCE_NAME=denethor-vm
EC2_INSTANCE_TYPE=t2.micro
EC2_PATH=/home/ec2-user/denethor
EC2_USER=ec2-user
VPC_ID=vpc-0123456789abcdef0
SG_ID=sg-0123456789abcdef0
SG_NAME=denethor-sg
SG_DESCRIPTION="Denethor security group"
AMI_ID=ami-0123456789abcdef0
AMI_NAME=denethor-ami
AMI_DESCRIPTION="Denethor AMI"
```

`scripts/aws/load_env_vars.sh` checks that all of these are set before any AWS script runs.

## Running on AWS Lambda

### 1. Configure the AWS CLI

```bash
aws configure          # the project uses sa-east-1 by default
aws sts get-caller-identity
```

To install the AWS CLI, follow the [AWS guide](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html). The second command returns your `UserId`, `Account` and `Arn` when the credentials work.

### 2. Create the bucket and upload the input data

S3 bucket names are global, so choose your own and set it in `conf/env.properties` (`[bucket] name=`) and in `.env` (`DENETHOR_S3_BUCKET`).

```bash
aws s3api create-bucket --bucket your-denethor-bucket --region sa-east-1 \
    --create-bucket-configuration LocationConstraint=sa-east-1
aws s3 cp resources/data/full_dataset s3://your-denethor-bucket/data/full_dataset --recursive
```

Send the bytes of the repository, as `git` checks them out (LF line endings): each transfer record carries the SHA-256 of the file, and the import refuses a file already recorded with another hash. A copy with other line endings (the published Lambda executions read one with CRLF) has another hash, so its executions are not imported into a database that has the published files.

### 3. Create the IAM role

```bash
cd scripts/aws/lambda/iam
./create_lambda_s3_role.sh
```

This creates the role named in `LAMBDA_S3_ACCESS_ROLE` and attaches `AmazonS3FullAccess`, `AWSLambdaBasicExecutionRole` and `AWSLambdaExecute`.

### 4. Publish the Lambda layers

```bash
cd scripts/aws/lambda
./deploy_layer.sh      # choose 1) base_layer
./deploy_layer.sh      # choose 2) denethor_layer
```

- `base_layer` holds the packages in `requirements_aws.txt` and the ClustalW Linux binary, which Lambda mounts at `/opt/python/clustalw-2.1-linux` (the path set in `env.properties`).
- `denethor_layer` holds the `src/denethor` library.

### 5. Deploy the functions

The executor invokes one function per activity **and** memory size (`tree_constructor_128`, `tree_constructor_256`, …), so deploy every configuration you plan to sweep:

```bash
cd scripts/aws/lambda

# Interactive; answer "all" to deploy the chosen function for every size in LAMBDA_MEMORY_SIZES
./deploy_lambda_function_menu.sh

# Or one configuration at a time (-a true appends the memory size to the function name)
./deploy_lambda_function.sh -f tree_constructor -r sa-east-1 -t 900 -m 128 -a true
```

The scripts always use the latest version of both layers. If the function already exists, its code and configuration are updated. Timeouts must be between 30 and 900 seconds, the Lambda maximum; the published executions used 900.

### 6. Run the workflow

A sweep is one command, from the repository root. For example, five memory sizes with input sets of 2, 5 and 10 files:

```bash
python src/run_on_aws_lambda.py --memory 128 256 512 1024 2048 --inputs first:2 --inputs first:5 --inputs first:10
```

The Lambda sweep of group 1 (`resources/logs/aws_lambda/run_1__first_n_files_002_to_050/`) has the same five memory sizes and eleven input sets: the first 2, 5, 10, 15, …, 50 files.

The three entry points, `src/run_on_aws_lambda.py`, `src/run_on_aws_ec2.py` and `src/run_locally.py`, each fixed to its provider, take the same options:

| Option | Meaning |
| --- | --- |
| `--spec`, `--env` | Workflow specification (default `conf/workflow_spec.json`) and environment properties (default `conf/env.properties`) |
| `--memory MB [MB ...]` | Memory sizes, in MB (default: 128 on Lambda, 1024 on EC2 and locally). On Lambda and EC2, each value must be a configuration of the provider in the specification |
| `--inputs SELECTION` | An input set: `first:N` (the first N files of the input folder), `random:N` or file names such as `ORTHOMCL1,ORTHOMCL256`. Repeat it for several sets of the same kind (default: `first:2`); two sets of the same size are refused |
| `--inputs-from RUN_METADATA` | Repeat the input sets and the active activities of an earlier run (path relative to the repository root) |
| `--seed` | With `random:N`: the seed of the draw. Without it, a seed is drawn and recorded in the run metadata as `run_details.seed`; the same seed repeats the draw |
| `--activities A,B` | Run only these activities; the others are set inactive |
| `--import` | Import the provenance of each execution right after it, in the same process (off by default; needs the database of `.env`; not available for local runs) |
| `--dry-run` | Print the plan and stop: no provider is called, no database is opened, no file is written |

Every input set runs once per memory size, and each pair is one workflow execution. Executions run one after the other; on Lambda, the functions are invoked synchronously.

The input selection (`--inputs`, `--inputs-from`, `--seed`) is a layer of these run scripts, made for the example workflow (`src/denethor/executor/input_selection.py`). It chooses the files of each input set and records how in the run details of the run metadata file, under the keys of the archived runs: `file_selection_mode`, `file_count_list`, `workflow_input_files_by_count` and, for a random draw, `seed`. The execution plan, the Monitor, the executor and the importer take the input sets as lists of files and do not know how they were chosen, and the database does not record it.

The run is recorded in `resources/logs/<provider>/run_metadata_<start time>.json`, the input for the provenance import. The file is written when the run starts and rewritten after each execution, so an interrupted run keeps the executions that finished. A failed execution (an activity raised an error, a Lambda call failed, ...) is recorded with its error, and the run goes on to the next execution. The exit code is `1` if any execution failed (or, with `--import`, any import), `0` otherwise, and `2` for invalid options.

Running does not need the database; only `--import` does (see [Capturing provenance](#capturing-provenance)).

## Running on Amazon EC2

On EC2, the activities run as plain Python modules in the process started on the instance, reading inputs from its disk, so run `src/run_on_aws_ec2.py` on the instance. The usual pattern is to replay the input sets of a Lambda run, so that both providers are measured on the same data.

```bash
cd scripts/aws/ec2
./manage_instances.sh create            # also: list | start | stop | terminate [instance-id]
./copy_denethor_to_instance.sh src      # conf/, src/, requirements_aws.txt
./copy_denethor_to_instance.sh data     # resources/data/full_dataset/
./copy_denethor_to_instance.sh libs     # ClustalW Linux binary
./connect_to_instance.sh
```

`manage_instances.sh create` launches an instance of the image `AMI_ID`, of type `EC2_INSTANCE_TYPE`, with the key pair `KEY_NAME` and the security group `SG_ID`, and prints its ID without recording it. The commands that act on an instance (`start`, `stop` and `terminate` of `manage_instances.sh`, and the other scripts) take its ID as their last argument or, without it, from `EC2_INSTANCE_ID` in `.env`. `create_amazon_linux_instance.sh` prepares an image with Python 3.11: it checks the key pair (`KEY_NAME`, `KEY_PATH`) and the VPC (`VPC_ID`), creates the security group `SG_NAME`, open to SSH, if it does not exist, launches an instance of `AMI_ID` and `EC2_INSTANCE_TYPE`, updates its packages, installs Python 3.11 and creates from it the image `AMI_NAME`, printing the IDs of the instance, which it leaves running, and of the image. Both scripts read `AMI_ID`: to launch instances from the new image with `manage_instances.sh create`, set `AMI_ID` to its ID.

On the instance, with the Python 3.11 that the scripts installed, install the dependencies (`copy_denethor_to_instance.sh src` already does it) and replay a Lambda run:

```bash
python3.11 -m pip install -r requirements_aws.txt
python3.11 src/run_on_aws_ec2.py --inputs-from resources/logs/aws_lambda/run_metadata_<timestamp>.json
```

The metadata file must be on the instance, at the path given to `--inputs-from`. The memory size is 1024 MB unless `--memory` says otherwise. Logs and the run metadata are written to `resources/logs/aws_ec2/`. Back on your machine, fetch them with:

```bash
./retrieve_log_file_from_instance.sh <search_term> [instance_id]
```

## Capturing provenance

### How it works

Every activity writes tab-separated log records whose first word is the record type:

```text
START RequestId: uuid_764d…	 Activity: tree_constructor	 Provider: local
FILE_TRANSFER RequestId: uuid_764d…	 TransferType: consumed	 FileName: ORTHOMCL1	 Bucket: denethor	 FilePath: data/full_dataset	 …
CONSUMED_FILES_INFO RequestId: uuid_764d…	 FilesCount: 1 files	 FilesSize: 1640 bytes	 TransferDuration: 0 ms	 …
TREE_CONSTRUCTOR RequestId: uuid_764d…	 Duration: 11.78 ms	 InputFile:ORTHOMCL1	 OutputFile:['tree_ORTHOMCL1.nexus']
PRODUCED_FILES_INFO RequestId: uuid_764d…	 FilesCount: 1 files	 FilesSize: 339 bytes	 …
END RequestId: uuid_764d…	 Activity: tree_constructor	 Provider: local
REPORT RequestId: uuid_764d…	 Duration: 124.46 ms	 Billed Duration: 124 ms	 …
```

The records shared by all activities (`START`, `END`, `FILE_TRANSFER`, `CONSUMED_FILES_INFO`, `PRODUCED_FILES_INFO`) are written by the instrumentation library and parsed by fixed rules. The fields of `REPORT` come from the `statistics` section of `conf/workflow_spec.json`, and the activity-specific records, such as `TREE_CONSTRUCTOR` or `MAF_DATABASE_AGGREGATOR`, from the `statistics` list of each activity. To capture a new metric, log it from the handler and declare it there.

Since release 1.1, each `FILE_TRANSFER` record ends with `FileHash: <sha256>`, the SHA-256 of the bytes of the file, which the instrumentation library computes after the transfer, outside the measured `TransferDuration`, on Lambda, on EC2 and locally.

For Lambda, the importer reads the CloudWatch log group `/aws/lambda/<activity>_<memory>`, restricted to the execution's time window. For EC2, it reads the log files already retrieved from the instance.

### 1. Create the database

```bash
createdb denethor
psql -d denethor -f database/maintenance/database_creation.sql
psql -d denethor -f database/maintenance/database_views.sql
psql -d denethor -f database/maintenance/database_procs.sql
```

Then set the `DENETHOR_DB_*` variables in `.env`. To start from the published executions instead of an empty database, restore the dump of `database/final_state/` ([Reproducing the published results](#reproducing-the-published-results)); importing an archived run into it writes nothing, because its executions are already there. The dump already has the procedure `delete_execution_data`, so the last command above is not needed after restoring it.

These scripts create the tables, views and procedure of the published database, except the table `file_metrics`, which belongs to [the file_metrics utility](#the-file_metrics-utility).

### 2. Import a run

```bash
python src/import_provenance.py resources/logs/aws_lambda/run_metadata_<timestamp>.json
```

Each argument is a run metadata file or a folder; a folder imports every run metadata file in it and skips the other JSON files (logs converted to JSON, run summaries). Both layouts of the archive are read: one file per group of executions (`run_metadata_<timestamp>.json`) and one file per execution (`wetag_<ms>_<n>_files__<memory>_memory.json`, runs 1 to 3). A block that a file does not carry (runs 1 and 2 have no provider, workflow or statistics block) comes from `conf/workflow_spec.json`.

For each execution, the importer registers the providers, configurations, workflow, activities and statistics it does not find, then the workflow execution, and then, for every active step, retrieves and parses the logs and stores the activations with their files, transfers and statistics. Each row is looked up by its natural key: the execution by `execution_tag`, an activation by its request id within the execution, a configuration by provider and memory size, the provider by tag, the workflow, activities and statistics by name. What is found is kept as it is, so importing a run again writes nothing, and importing a metadata file that has gained executions adds only the new ones. Each activation is written in one transaction with its transfers and statistics: if an import stops, what was committed stays, and running the same command again imports what is missing (except after a refusal of a hash, below). The output ends with the activations imported and already recorded for each execution. An activation that is already recorded is not completed: one written in part by an earlier release (whose importer committed row by row and could stop between the activation and its transfers) stays as it is. The import warns about it on the error output, by execution, when the `consumed_files_count + produced_files_count` of an activation already recorded differs from its rows of `execution_file`, and ends with code 0; to import such an execution again, delete it with `CALL delete_execution_data('wetag_…')` and run the import again.

A failed execution is imported too: its `workflow_execution.info` gets `FAILED: <activity>: <ErrorType>: <message>`. The activations of the activities before the failed one are imported as usual, those of the failed activity are imported if its log exists, and the activities after it are not imported, so their logs are not needed. The error lines found in the logs (a Lambda "Task timed out" line, an `[ERROR]` line) go to `service_execution.error_message` of the activation. On a VM, the activities run in the process of the run script (as in local runs, which are not imported), so the activation that raised has its START record and no END: in the failed activity, it is recorded with the end of the execution as `end_time`, its duration counted from its START, and the error of the run metadata file in `error_message` (when its log has no error line); the complete activations of the same activity are imported as usual. The failed execution ends imported and the import goes on to the next executions of the file. Anywhere else, an activation without END is an error (a truncated log): in a completed execution, in an activity before the failed one, or in a failed execution whose `failed_activity` is not recorded. So is an activation without END whose START comes after the end of the execution. Such an error stops the import of the file at that execution. A completed execution still needs every log. The run metadata file has optional keys for this: `run_details.seed` (the seed of a `random:N` draw) and, per execution, `errors` (a list of strings) and `failed_activity`. The rest of its format is unchanged.

Every file is recorded with its SHA-256 (`file.file_hash_code`, `NOT NULL`). It is the `FileHash` of the transfer record, 64 lowercase hexadecimal digits; the logs written before release 1.1 have none, and for them it comes from `database/file_hashes.csv`, the manifest of the 1,437 files of the published executions (the values of adjustment 03), looked up by file name and path. The manifest applies only to a record without the field: an empty or malformed `FileHash` is an error. A file is identified by its location (name, bucket and path):

- same location and same hash: the same file, and its row is reused;
- same hash in another location: another row, with the same content;
- same location with another hash: another file in the same place; the import refuses it and never overwrites the recorded row.

The import refuses the activation, writing nothing of it, and ends with code 1, when a transfer has a `FileHash` that is not a SHA-256, when it has none and its file is not in the manifest, and when a file is already recorded with another hash; the message gives the activation, the file and the values read. Before the first write, it also stops with code 1 when a file of the database has no hash: a database restored from the dump of 2025-06-29 needs the adjustments first ([database/adjustments/README.md](database/adjustments/README.md)), and one imported with a release older than 1.1 needs the hashes filled in. The import never fills in or changes a hash.

After a refusal of a hash, running the same command again stops at the same point. When the hash differs from the recorded one, the recorded value is kept; the probable causes are a copy of the file with other line endings (CRLF), the same location rewritten with other content, or an altered log. There are two ways out: import the execution into another database, or check the bytes of the file (`sha256sum`) and, if the recorded value is the wrong one, fix the row of `file` and import again:

```sql
UPDATE file SET file_hash_code = '<sha256 of the file>'
WHERE file_name = 'tree_ORTHOMCL1.nexus' AND file_bucket = 'denethor' AND file_path = 'tree/tree_ORTHOMCL1.nexus';
```

The run scripts can also import each execution right after it, with `--import` ([6. Run the workflow](#6-run-the-workflow)).

With `--offline`, the importer never calls AWS: it reads the log files that an earlier import saved, from the folder of each metadata file or from `--logs-dir`, writes nothing next to them, and checks that the log of every active step exists before the first write of an execution. This is how a run archived under `resources/logs/` is imported again without an AWS account:

```bash
python src/import_provenance.py resources/logs/aws_lambda/run_1__first_n_files_002_to_050 --offline
```

The offline import covers the 228 executions of groups 1 to 4 (folders `run_1` to `run_4` of `resources/logs/aws_lambda/` and `resources/logs/aws_ec2/`); the test executions (`we_id` 1 to 67) and the table `file_metrics` are not covered. The result is the database before the adjustments: it equals the dump of 2025-06-29 (`database/backup_29-06-2025/`) apart from the 642,400 duplicated transfer rows of the dump and the estimated input transfer of `maf_database_creator` on Lambda in groups 1 to 3, where the logs hold the measured value. It is not the published database, which is that dump after the adjustments of `database/adjustments/`; the adjustments address rows by identifier and are written for the dump. `scripts/verify_import_from_logs.sh` runs this comparison (about 45 minutes). A configuration the database lacks takes the values of the file it comes from, so in an empty database the configurations come from `conf/workflow_spec.json` when runs 1 or 2 are imported first.

### Data model

```mermaid
erDiagram
    provider ||--o{ provider_configuration : has
    workflow ||--o{ workflow_activity : has
    workflow ||--o{ workflow_execution : has
    workflow_execution ||--o{ service_execution : contains
    workflow_activity ||--o{ service_execution : "executed as"
    provider_configuration ||--o{ service_execution : "runs on"
    service_execution ||--o{ execution_file : "reads or writes"
    file ||--o{ execution_file : "referenced by"
    service_execution ||--o{ execution_statistics : records
    statistics ||--o{ execution_statistics : defines
```

| Table | Content |
| --- | --- |
| `provider`, `provider_configuration` | Execution environments and their configurations (memory, vCPU, timeout, storage) |
| `workflow`, `workflow_activity` | Workflow definition |
| `workflow_execution` | One row per execution tag: start/end time, duration, input list, runtime data |
| `service_execution` | One row per invocation: request ID, duration, billed and init duration, memory, consumed/produced file counts, sizes and transfer times |
| `file`, `execution_file` | Files, each with its SHA-256, and each consumed or produced transfer |
| `statistics`, `execution_statistics` | Custom statistics and their values |
| `vm_configurations`, `bucket_ranges` | VM types (slowdown, cost, storage, bandwidth) and S3 pricing tiers |

Useful extras: the views `vw_task` (the distinct tasks, activity + inputs + outputs, used for instance generation), `vw_service_execution_task` and `vw_service_execution_files_agg`, on which the two are built, `vw_file_type`, `vw_function_catalog`, `vw_file` and `vw_execution_file_detail` (one row per activation, file and transfer type, read by the derivation-path query); the procedure `CALL delete_execution_data('wetag_…')`, which deletes one execution's data; and the evaluation queries in `database/provenance_queries/` and `database/article_queries/`. `database/schema.sql` is the complete schema of the published database (14 tables, 7 views and the procedure `delete_execution_data`): besides the tables above, it has `file_original_values`, with the size of the input files as the functions read them, and `file_metrics`.

The diagram of that schema, with every table, column and key and the seven views, is in [docs/schema/denethor_schema_v1.1.pdf](docs/schema/denethor_schema_v1.1.pdf). Its TikZ source, `docs/schema/denethor_schema_v1.1.tex`, is generated from `database/schema.sql` by `docs/schema/generate_schema_tikz.py`, which also checks an existing source against the schema (`--check`).

## Exporting provenance as W3C PROV

`src/export_provenance.py` writes the provenance recorded in the database as a W3C PROV document. Choose one lens:

```bash
# Derivation path of a file in one execution (forward by default; --direction backward for its origin)
python src/export_provenance.py --file ORTHOMCL625 --execution 140

# One activation, with what it used and produced
python src/export_provenance.py --activation <se_id> --format json

# A whole workflow execution (we_id or execution tag), as an SVG graph
python src/export_provenance.py --execution wetag_1745267033712 --format svg -o execution.svg
```

| Option | Meaning |
| --- | --- |
| `--format` | `provn` (default), `json`, `xml`, `dot` or `svg` |
| `--detailed` | One PROV activity per activation, with times, sizes and hashes. Without it, one per activity of the workflow, no attributes |
| `--direction`, `--levels`, `--scope` | With `--file`: what derives from the file or where it comes from, how many steps to follow (1 to 20, default 10), and whether to follow only the activations that handle the same input (`main`, default) or every activation that consumed a file of the path (`full`) |
| `--derivations` | With `--execution` alone: also list `wasDerivedFrom` file by file |
| `--dsn`, `--output` | Database URL (default: the `DENETHOR_DB_*` variables) and output file (default: the terminal) |

The SVG is drawn by the exporter itself; the DOT output can be rendered with Graphviz (`dot -Tsvg`).

## Generating scheduling instances

An instance file describes a workflow scheduling problem in six tab-separated sections:

| Section | Content |
| --- | --- |
| Header | Number of tasks, configurations, data items, VMs, buckets and price tiers; maximum running time and financial cost |
| Tasks | DAG nodes: activity, type (VM or function), VM CPU time, input and output data IDs |
| Data | Size, average read/write times, static or produced |
| VM info | CPU slowdown, cost per second, storage, bandwidth |
| Time × cost matrix | Per task and function configuration: cost, total, init, CPU, read and write times |
| Bucket ranges | Storage price tiers |

Times are in seconds, sizes in bytes and costs in USD. The full specification is in [docs/instance_file_format.md](docs/instance_file_format.md).

### From real executions

`src/generate_instances.py` reads the workflow executions recorded in the database and writes one instance per input set, combining the Lambda executions and the EC2 execution of that set:

```bash
# List the input sets and their executions, write nothing
python src/generate_instances.py 68-134 --list

# One instance: Lambda executions 68 to 72 (128 to 2048 MB) and EC2 execution 124
python src/generate_instances.py 68-72 124 --output-dir resources/data/instance_files
```

The generator does not use an execution whose `workflow_execution.info` is set: a failed execution, or one of the 15 test executions marked by `database/adjustments/08`. Given alone, such an execution stops the generator with an error; inside a range it is left out and listed on the error output. The WE_IDs are optional when `--validate` is given ([Validation](#validation)).

Find the IDs of the executions to combine (`we_id` in `workflow_execution`) with `--list`; the execution groups are listed in [database/README.md](database/README.md). Files are named `I<inputs>_T<tasks>_C<configs>_D<data>_VM<vms>__fx<we_ids>__vm<we_ids>.txt`. The generator stops with an error when an execution given alone does not exist or has no activations, when an input set has no function execution or no VM execution, and when the sections of the instance do not agree (for example, a task without computation time in the VM executions, or not run in every configuration found). It does not check that every Lambda configuration is there: `68-71 124` (four of the five memory sizes) writes an instance with four configurations.

| Option | Meaning |
| --- | --- |
| `--limits` | Rule for the time and cost limits of the header: `rational` (default), the makespan of the plan aimed at cost and the cost of the plan aimed at time, widened by `--margin` (default 0.25) so that no feasible schedule is excluded ([docs/instance_file_format.md](docs/instance_file_format.md)); `sequential`, the longest execution and the dearest configuration measured |
| `--max-time`, `--max-cost` | Write these limits in the header instead |
| `--layout` | `full` (default): every digit of the measured values; `fixed`: 10 decimal places in times, 14 in costs |
| `--gb-second-price`, `--request-price` | Function prices (defaults: USD 0.0000166667 per GB-second and USD 0.0000002 per request) |
| `--dsn` | SQLAlchemy URL of the database (default: the `.env` file) |

`resources/data/instance_files/phylotreeminer/` holds the 38 instances of the published executions, with a manifest (`instances.csv`) that gives, for each one, the executions it comes from and its SHA-256. The thesis uses 42 instances: these 38, measured, and four larger ones (`I125_T376`, `I150_T451`, `I175_T526` and `I201_T604`), extrapolated from these executions and not in this repository. The files `I060` to `I100` replace the ones of release V1.0, which were generated from the database with the duplicated rows of `execution_file` and were inconsistent ([phylotreeminer/README.md](resources/data/instance_files/phylotreeminer/README.md)).

### Validation

```bash
# Validate the published instances (the default), without a database
python src/generate_instances.py --validate

# Validate files or whole directories, and also write a JSON report
python src/generate_instances.py --validate path/to/instance.txt path/to/dir --output-json report.json

# Generate instances and validate each file just written (the WE_IDs come before --validate)
python src/generate_instances.py 68-72 124 --validate
```

The validator checks header counts against section rows, ID references across sections, the static/dynamic marking of the files against the task lists, value domains, the storage price ranges, the counts in the file name, whether each configuration's duration matches CPU + read + write (`task_time_init` is not part of it), and the origin (rule V7.2): the executions in the file name (`__fx<ids>__vm<ids>`) or, when the name has none, in the `instances.csv` next to the file must be well formed, with at least one function execution, at least one VM execution and none in both. A warning flags a task whose mean read or write time in the matrix differs from the times of its files in the data section, a read time given for a file that no task reads (the generator writes `None`; the schedule never uses the value), an origin that cannot be checked, and a number of function executions that differs from `#config`. It exits with `0` (no errors; warnings allowed), `1` (no files found) or `2` (errors found). The JSON report lists the files checked under `paths`. The 38 published instances pass without errors or warnings.

The rules are in `src/denethor/instance_generator/validation.py`. `src/denethor/instance_generator/instance_io.py` provides the parser (`InstanceParser` → `ParsedInstance`) for use in your own code.

## The file_metrics utility

`src/file_metrics/` measures how long it takes to download and upload files of different sizes between S3 and Lambda (`lambda/`) or EC2 (`ec2/`), with its own schema and queries in `src/file_metrics/database/`. `src/file_metrics/generate_test_files.py` creates test files from 500 KB to 50 MB in `resources/data/test_download_files/`.

## Experiment data in this repository

The repository includes the raw data of the experiments run with Denethor, so the analyses can be reproduced without new cloud runs:

- `resources/logs/aws_lambda/` and `resources/logs/aws_ec2/`: logs and run metadata of the Lambda and EC2 campaigns (`run_1` to `run_4`: 2 to 50 input files with first-n or random selection, and 60 to 100 input files).
- `database/backup_29-06-2025/`: the PostgreSQL dump of the provenance database as recorded, and the CSV export of its tables.
- `database/adjustments/`: the scripts that take the restored dump to the final state of the database (01 to 12), each with what it changes, why, the expected result and how to undo it.
- `database/final_state/`: the dump of the database in that final state, the one the evaluation queries read.
- `database/provenance_queries/`: the 14 evaluation queries of the thesis (Q1 to Q12, Q10a and the count of custom statistics), their outputs, their timings and the script that checks them.
- `database/article_queries/`: the query of the duration and cost of `tree_constructor` and the PROV-N document of the derivation path of `ORTHOMCL625`.
- `resources/data/instance_files/phylotreeminer/`: the 38 scheduling instances of those executions.

## Tests

```bash
python -m pytest
```

The tests cover the provenance exporter and its command-line script; the provenance importer (offline, from short logs cut from the archived ones: both layouts of the metadata, failed executions, the values written and a second import that writes nothing); the SHA-256 of the files, from the activation to the database, with the manifest `database/file_hashes.csv` and adjustment 03; the procedure `delete_execution_data`; the execution plan, the input selection, the execution monitor and the run entry points (with fake activities); the Lambda client of the run scripts, with a handler that answers in place of AWS; the instance generator and its validator; the reader of the workflow specification; and the guards that keep the tests and the import of any module from calling AWS. They run in about three minutes and make no request to AWS. The tests that need a database start a scratch PostgreSQL server in a temporary folder, so `initdb` and `pg_ctl` must be installed (set `DENETHOR_TEST_PG_BIN` to their folder if they are not found); without them, those tests are skipped.

## Further documentation

| Document | Content |
| --- | --- |
| [CHANGELOG.md](CHANGELOG.md) | What changed in each release, and the names that changed since V1.0 |
| [database/README.md](database/README.md) | The provenance database: dumps, CSV export, execution groups, duplicated rows |
| [database/adjustments/README.md](database/adjustments/README.md) | The adjustment scripts, their order and how to undo them |
| [database/provenance_queries/README.md](database/provenance_queries/README.md) | The evaluation queries, their outputs and timings |
| [database/article_queries/README.md](database/article_queries/README.md) | The query and the provenance document of the article |
| [docs/schema/denethor_schema_v1.1.pdf](docs/schema/denethor_schema_v1.1.pdf) | Diagram of the schema of the published database |
| [docs/reproducing.md](docs/reproducing.md) | Reproducing the published results without an AWS account, step by step |
| [docs/aws_lambda.md](docs/aws_lambda.md) | What the deployment scripts create on AWS Lambda: IAM role, layers and functions |
| [docs/instance_file_format.md](docs/instance_file_format.md) | Instance file format, field by field |
| [docs/vm_pricing_note.md](docs/vm_pricing_note.md) | The VM panel of the instances and its prices |
| [resources/data/instance_files/phylotreeminer/README.md](resources/data/instance_files/phylotreeminer/README.md) | The 38 published scheduling instances and their manifest |
| [resources/libs/README.md](resources/libs/README.md) | The ClustalW binaries, their origin and license |

## Known limitations

- Executions run one after the other, and with `--import` each import runs before the next execution starts.
- The EC2 provider runs the handlers on the machine where the script is started; there is no remote invocation from a separate orchestrator yet.
- Provenance import supports the `aws_lambda` and `aws_ec2` providers; local runs produce logs and metadata but are not imported.
- On Lambda, the run scripts wait up to 960 s for the response of each activation (`READ_TIMEOUT_S` in `src/denethor/executor/invoker_lambda.py`, the `read_timeout` of the boto3 client), longer than the timeout of any function, which Lambda limits to 900 s: an activation that reaches the timeout of its function ends with the Lambda error `Task timed out`, and the execution is recorded as failed. The client sends each request once (`total_max_attempts=1` in the same file), so a throttled request or a connection error also ends the execution as failed, and no activation is invoked twice. The published executions ran before this change; their longest activation took 91.7 s, less than the wait of the client then.
- The Lambda functions use the `python3.10` runtime, on which the published executions ran. AWS deprecated it on 31 October 2026 and will block the creation of new functions with it; a new deployment needs a later runtime, which this release has not been tested on.
- This release was validated without AWS. The published executions ran with earlier code, and two changes that affect cloud runs were exercised only on a local machine: the capture of `FileHash` by the handlers, in the tests in EC2 mode, where the handlers run in the test process; and the Lambda client of the run scripts (the 960 s wait and the single attempt), with a handler that answers in place of AWS.

## Support

Questions and bug reports: please open an issue at <https://github.com/UFFeScience/denethor/issues>.

## Academic context

Denethor was developed in a doctoral thesis at the Institute of Computing of the Fluminense Federal University (UFF), in the [UFFeScience](https://github.com/UFFeScience) research group, which develops open tools and research for data-intensive science, workflows, and distributed computing. The scheduling instances it generates are the measured instances of the FLEXE+ scheduler ([UFFeScience/flexe_plus](https://github.com/UFFeScience/flexe_plus)).

## Citation

If Denethor contributes to your research, please cite the software and the publications that describe it. GitHub's "Cite this repository" button reads [CITATION.cff](CITATION.cff).

```bibtex
@software{denethor,
  author  = {Ribeiro, Marcello W. M. and Jehle, Miguel and de Paula, Ubiratam and Kunstmann, Liliane and
             Frota, Yuri and Rosseti, Isabel and de Oliveira, Daniel},
  title   = {Denethor: Execution, Provenance Capture and Instance Generation for
             Scientific Workflows on Serverless and Virtual Machine Environments},
  version = {V1.1},
  year    = {2026},
  url     = {https://github.com/UFFeScience/denethor},
  note    = {UFF eScience Group, Instituto de Computa{\c{c}}{\~a}o, Universidade Federal Fluminense}
}

@inproceedings{ribeiro2025dataflow,
  author    = {Ribeiro, Marcello W. M. and de Paula, Ubiratam and Kunstmann, Liliane and
               Frota, Yuri and Rosseti, Isabel and de Oliveira, Daniel},
  title     = {Dataflow Analysis of Serverless Scientific Applications using Provenance Data},
  booktitle = {Anais do XL Simp{\'o}sio Brasileiro de Bancos de Dados (SBBD 2025)},
  publisher = {SBC},
  year      = {2025},
  pages     = {56--69},
  doi       = {10.5753/sbbd.2025.247000}
}

@phdthesis{ribeiro2026thesis,
  author  = {Ribeiro, Marcello Willians Messina},
  title   = {Uma Abordagem para Escalonamento de Workflows Cient{\'i}ficos em Ambientes de Nuvem H{\'i}bridos {VM}--Serverless},
  school  = {Instituto de Computa{\c{c}}{\~a}o, Universidade Federal Fluminense},
  address = {Niter{\'o}i, RJ, Brazil},
  year    = {2026},
  note    = {In Portuguese}
}
```

## License

Denethor is released under the [GNU General Public License](LICENSE), version 3 or (at your option) any later version. The data produced with it and distributed in this repository (execution logs and run metadata, database dumps, CSV files and scheduling instances) are distributed under the same license. The 201 input FASTA files in `resources/data/full_dataset/` are third-party protein sequences, redistributed as obtained under the terms of their original sources.
