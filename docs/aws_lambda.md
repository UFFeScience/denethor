# Deploying the workflow on AWS Lambda

This page says what each deployment script of `scripts/aws/lambda/` creates on AWS. The steps, in the order to run
them, are in the [README](../README.md#running-on-aws-lambda), sections 3 to 5.

## What is created

| Step | Script | What it creates |
| :--- | :--- | :--- |
| 1 | `iam/create_lambda_s3_role.sh` | The IAM role that the functions assume |
| 2 | `deploy_layer.sh` | Two layers: the Python packages with the ClustalW binary, and the `denethor` library |
| 3 | `deploy_lambda_function.sh`, `deploy_lambda_function_menu.sh` | One function per activity and memory size |

## Requirements

- An AWS account and the AWS CLI, configured as in section 1 of the [README](../README.md#running-on-aws-lambda).
- The variables of the `.env` file ([README](../README.md#configuration), "Environment variables"), which the
  scripts read.

Each script is run from its own folder.

The functions and the layers use the runtime of `PYTHON_RUNTIME`, `python3.10`, which AWS has deprecated: see
[Known limitations](../README.md#known-limitations) before a new deployment.

## IAM role

```bash
cd scripts/aws/lambda/iam
./create_lambda_s3_role.sh
```

The script creates the role named in `LAMBDA_S3_ACCESS_ROLE` with the trust policy of
`scripts/aws/lambda/iam/lambda_trust_policy.json`, which lets the Lambda service assume the role, and attaches the
AWS-managed policies `AmazonS3FullAccess`, `AWSLambdaBasicExecutionRole` and `AWSLambdaExecute`.

## Layers

```bash
cd scripts/aws/lambda
./deploy_layer.sh      # choose 1) base_layer
./deploy_layer.sh      # choose 2) denethor_layer
```

Each run builds one layer in `.tmp/lambda/<layer>/python`, compresses it and publishes it for the `python3.10`
runtime in `AWS_REGION`.

| Layer | Content |
| :--- | :--- |
| `base_layer` | The packages of `requirements_aws.txt`, installed for Python 3.10, and the ClustalW Linux binary (`resources/libs/clustalw-2.1-linux`) |
| `denethor_layer` | The `src/denethor` library |

## Functions

```bash
cd scripts/aws/lambda
./deploy_lambda_function_menu.sh                                                     # interactive
./deploy_lambda_function.sh -f tree_constructor -r sa-east-1 -t 900 -m 128 -a true   # one configuration
```

`deploy_lambda_function.sh` packages the handler of one activity (`src/lambda/<activity>*`; for
`maf_database_aggregator`, also `src/lambda/maf_database_creator_core.py`, which its handler imports) and creates the
function with the runtime of `PYTHON_RUNTIME`, the handler `<activity>.handler`, the role of `LAMBDA_S3_ACCESS_ROLE`
and the latest version of both layers. If the function already exists, its code and configuration are updated.

The executor invokes the function `<activity>_<memory>`, for example `tree_constructor_128`
(`src/denethor/executor/invoker_lambda.py`), so each function is deployed with the memory size appended to its name
(`-a true`). Answering `all` in `deploy_lambda_function_menu.sh` deploys the chosen activity for every size in
`LAMBDA_MEMORY_SIZES`, with the memory size appended.

Timeouts must be between 30 and 900 seconds, the Lambda maximum; the published executions used 900.
