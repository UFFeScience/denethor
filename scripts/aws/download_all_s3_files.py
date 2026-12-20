"""Download every object under a prefix of an S3 bucket to a local folder.

Usage: python scripts/aws/download_all_s3_files.py <bucket> <prefix> <destination folder>
"""
import argparse
import os

import boto3


def download_files_from_path(bucket_name, bucket_path, destination_folder):
    # S3 client
    s3 = boto3.client('s3')

    # Objects of the bucket under the prefix
    response = s3.list_objects_v2(Bucket=bucket_name, Prefix=bucket_path)

    # Stop when there is no object under the prefix
    if 'Contents' not in response:
        print(f"The prefix '{bucket_path}' of the bucket '{bucket_name}' is empty or does not exist.")
        return

    # Download each object
    for obj in response['Contents']:
        file_name = obj['Key']
        # The local path is the key without the prefix
        relative_path = os.path.relpath(file_name, bucket_path)
        destination_path = os.path.join(destination_folder, relative_path)

        # Create the folders when needed
        os.makedirs(os.path.dirname(destination_path), exist_ok=True)

        print(f"Downloading {file_name} to {destination_path}...")
        s3.download_file(bucket_name, file_name, destination_path)

    print("Download finished.")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Download every object under a prefix of an S3 bucket.")
    parser.add_argument("bucket", help="name of the S3 bucket")
    parser.add_argument("prefix", help="key prefix of the objects to download (e.g. tree)")
    parser.add_argument("destination", help="local folder that receives the objects (e.g. resources/data/tree_files)")
    args = parser.parse_args(argv)
    download_files_from_path(args.bucket, args.prefix, args.destination)


if __name__ == "__main__":
    main()
