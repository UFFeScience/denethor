# Repository Domains

This repository intentionally keeps related parts in a single codebase.

## 1) Denethor core
- Purpose: execute the workflow, capture its provenance, export the provenance as W3C PROV and generate
  scheduling instances from the recorded executions.
- Main paths:
- `src/denethor/`
- `src/run_workflow_on_aws_lambda.py`
- `src/run_workflow_on_aws_ec2_or_local.py`
- `src/import_provenace_using_metadata_file.py`
- `src/export_provenance.py`
- `src/generate_instances.py`

## 2) Provenance database
- Purpose: the schema, the maintenance and adjustment scripts, the published database and the evaluation queries.
- Main path:
- `database/`

## 3) Example workflow (Lambda/Local/VM)
- Purpose: executable scientific workflow used as workload and metric source.
- Main paths:
- `src/lambda/`
- `conf/workflow_spec.json`

## 4) file_metrics utility
- Purpose: small utility for file transfer time measurements (upload/download).
- Main path:
- `src/file_metrics/`

## 5) Instance validation and cost analysis
- Purpose: validate the consistency of instance files and compare the cost of running each task on functions
  and on VMs.
- Main paths:
- `src/instance_modeling/validate_instance_file.py`
- `src/instance_modeling/instance_cost_analysis.py`
- `src/instance_modeling/local_maf_runner.py` (local replica of activities 3 and 4, used to compute the file hashes)

## Why all in one repository?
Operationally, these parts depend on each other in the same execution and data lifecycle:
workflow execution -> metrics/provenance capture -> provenance database -> instance generation -> validation and
analysis.
