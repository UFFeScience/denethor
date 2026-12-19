#!/bin/bash

# Load environment variables
source ../../../scripts/aws/load_env_vars.sh

# Get the public DNS of the instance
instance_dns=$(aws ec2 describe-instances --instance-ids "$EC2_INSTANCE_ID" \
  --query "Reservations[0].Instances[0].PublicDnsName" --output text)

if [ -z "$instance_dns" ]; then
  echo "Could not get the DNS of the instance."
  exit 1
fi

echo "Connecting to the instance: $instance_dns"

# Create the file_metrics directory in the home of the remote user, if it does not exist
ssh -i "$KEY_PATH" "$EC2_USER@$instance_dns" "mkdir -p ~/file_metrics"

# Copy file_metrics_ec2.py to the instance
scp -i "$KEY_PATH" file_metrics_ec2.py "$EC2_USER@$instance_dns:~/file_metrics/file_metrics.py"

echo "file_metrics.py copied to the EC2 instance."

REMOTE_OUTPUT_DIR="~/file_metrics/"
LOCAL_OUTPUT_DIR="logs"

# S3_PREFIX=data/test_download_files/
# S3_PREFIX=subtree/
S3_PREFIX=$DENETHOR_S3_FULL_DATASET

# Create the remote output directory and run the script
echo "Running file_metrics.py on the EC2 instance..."
ssh -t -i "$KEY_PATH" "$EC2_USER@$instance_dns" "mkdir -p $REMOTE_OUTPUT_DIR && python3 -u ~/file_metrics/file_metrics.py $DENETHOR_S3_BUCKET $S3_PREFIX $REMOTE_OUTPUT_DIR"

if [ $? -ne 0 ]; then
  echo "The script failed on the EC2 instance."
  exit 1
fi

echo "Run completed. Copying the report to the local machine..."

# Find the most recent report on the remote instance
latest_report=$(ssh -i "$KEY_PATH" "$EC2_USER@$instance_dns" "ls -t $REMOTE_OUTPUT_DIR/download_report_*.json | head -n 1")

if [ -z "$latest_report" ]; then
  echo "No report file found on the instance."
  exit 1
fi

# Create the local output directory, if it does not exist
mkdir -p "$LOCAL_OUTPUT_DIR"

# Copy the report file to the local directory
scp -i "$KEY_PATH" "$EC2_USER@$instance_dns:$latest_report" "$LOCAL_OUTPUT_DIR"

if [ $? -eq 0 ]; then
  echo "Report copied to $LOCAL_OUTPUT_DIR"
else
  echo "Could not copy the report."
  exit 1
fi
