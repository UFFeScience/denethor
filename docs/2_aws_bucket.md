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

The files sent must be the bytes of the repository, as `git` checks them out (LF line endings; `.gitattributes` keeps
`resources/data/` from being converted). Each `FILE_TRANSFER` record carries the SHA-256 of the file, and the
provenance import refuses a file already recorded with another hash: the executions that read another copy (with
CRLF line endings, for example) are not imported into a database that has the published files.
