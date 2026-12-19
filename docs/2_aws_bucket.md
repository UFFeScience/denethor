## Create S3 Buckets

It will be necessary to create one S3 bucket to store the input and output files of the Lambda functions. S3 bucket
names are global, so choose your own and set it in `conf/env.properties` (`[bucket] name=`) and in `.env`
(`DENETHOR_S3_BUCKET`); the commands below use `your-denethor-bucket`.

```bash
aws s3api create-bucket --bucket your-denethor-bucket --region sa-east-1 --create-bucket-configuration LocationConstraint=sa-east-1
```

Verify that the bucket was created correctly:

```bash
aws s3api list-buckets
```

Copy the input data to the bucket, from the repository root:

```bash
aws s3 cp resources/data/full_dataset s3://your-denethor-bucket/data/full_dataset --recursive
```
