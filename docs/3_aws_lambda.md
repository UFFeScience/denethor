## Lambda Functions Preparation

The workflow on AWS Lambda needs an IAM role, two layers and one function per activity and memory size. The scripts
of `scripts/aws/lambda/` create all of them; the steps are in the [README](../README.md#running-on-aws-lambda),
sections 3 to 5. This page says what each script creates. The scripts read the variables of the `.env` file
([README](../README.md#configuration), "Environment variables") and are run from their own folder.

### IAM role

```bash
cd scripts/aws/lambda/iam
./create_lambda_s3_role.sh
```

The script creates the role named in `LAMBDA_S3_ACCESS_ROLE` with the trust policy of
`scripts/aws/lambda/iam/lambda_trust_policy.json`, which lets the Lambda service assume the role, and attaches the
AWS-managed policies `AmazonS3FullAccess`, `AWSLambdaBasicExecutionRole` and `AWSLambdaExecute`.

### Layers

```bash
cd scripts/aws/lambda
./deploy_layer.sh      # choose 1) base_layer
./deploy_layer.sh      # choose 2) denethor_layer
```

Each run builds one layer in `.tmp/lambda/<layer>/python`, compresses it and publishes it for the `python3.10`
runtime in `AWS_REGION`:

| Layer | Content |
| --- | --- |
| `base_layer` | The packages of `requirements_aws.txt`, installed for Python 3.10, and the ClustalW Linux binary (`resources/libs/clustalw-2.1-linux`) |
| `denethor_layer` | The `src/denethor` library |

### Functions

```bash
cd scripts/aws/lambda
./deploy_lambda_function_menu.sh                                                     # interactive
./deploy_lambda_function.sh -f tree_constructor -r sa-east-1 -t 900 -m 128 -a true   # one configuration
```

`deploy_lambda_function.sh` packages the handler of one activity (`src/lambda/<activity>*`; for
`maf_database_aggregator`, also `src/lambda/maf_database_creator_core.py`, which its handler imports) and creates the
function with the runtime of `PYTHON_RUNTIME` (`python3.10`), the handler `<activity>.handler`, the role of
`LAMBDA_S3_ACCESS_ROLE` and the latest version of both layers. If the function already exists, its code and
configuration are updated.

The executor invokes the function `<activity>_<memory>`, for example `tree_constructor_128`
(`src/denethor/executor/invoker_lambda.py`), so each function is deployed with the memory size appended to its name
(`-a true`). Answering `all` in `deploy_lambda_function_menu.sh` deploys the chosen activity for every size in
`LAMBDA_MEMORY_SIZES`, with the memory size appended. Timeouts must be between 30 and 900 seconds, the Lambda maximum;
the published executions used 900.
