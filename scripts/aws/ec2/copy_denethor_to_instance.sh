#!/bin/bash

# Load environment variables
source ../load_env_vars.sh

# Repository root on this machine and on the instance, with a trailing slash
local_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)/"
ec2_dir="${EC2_PATH%/}/"

# Define mappings for parameters
declare -A param_map=(
    ["src"]="conf/ src/ requirements_aws.txt"
    ["data"]="resources/data/full_dataset/"
    ["libs"]="resources/libs/clustalw-2.1-linux/"
)

# Validate input parameter
if [[ -z "${param_map[$1]}" ]]; then
    echo "Invalid parameter. Use one of: src, data, libs"
    echo "Usage: $0 {src | data | libs} [instance-id]"

    exit 1
fi

# Get the entries to copy based on the parameter
selected_entries=(${param_map[$1]})

# Check if key pair file exists
if [ ! -f "$KEY_PATH" ]; then
    echo "Key pair file not found: $KEY_PATH"
    exit 1
fi


# Check if instance ID is provided, otherwise use the environment variable
instance_id=${2:-$EC2_INSTANCE_ID}

# Retrieve the public DNS of the instance
instance_dns=$(aws ec2 describe-instances --instance-ids "$instance_id" --region "$AWS_REGION" --query "Reservations[0].Instances[0].PublicDnsName" --output text)

if [ -z "$instance_dns" ]; then
    echo "Failed to retrieve the public DNS for instance ID: $instance_id"
    exit 1
fi

# Process each selected entry
for entry in "${selected_entries[@]}"; do
    # Delete existing files in the EC2 instance
    echo "Deleting $entry in the EC2 instance..."
    ssh -i "$KEY_PATH" $EC2_USER@"$instance_dns" "rm -rf ${ec2_dir}${entry}"

    # Ensure the remote directory exists
    echo "Creating directory $entry in the EC2 instance..."
    dir=$(dirname "${ec2_dir}${entry}")
    ssh -i "$KEY_PATH" $EC2_USER@"$instance_dns" "mkdir -p $dir"

    # Copy entry to the EC2 instance
    echo "Copying $entry to the EC2 instance..."
    if [[ -d "${local_dir}${entry}" ]]; then
        scp -i "$KEY_PATH" -r "${local_dir}${entry}" $EC2_USER@"$instance_dns":"${ec2_dir}${entry}"
    else
        scp -i "$KEY_PATH" "${local_dir}${entry}" $EC2_USER@"$instance_dns":"${ec2_dir}${entry}"
    fi
done

# If requirements file was copied, install the dependencies
if [[ " ${selected_entries[@]} " =~ " requirements_aws.txt " ]]; then
    echo "Installing dependencies in the EC2 instance..."
    ssh -i "$KEY_PATH" $EC2_USER@"$instance_dns" "python3.11 -m pip install -r ${ec2_dir}requirements_aws.txt"
fi

echo "Ensuring the logs directory exists in the EC2 instance..."
ssh -i "$KEY_PATH" $EC2_USER@"$instance_dns" "mkdir -p ${ec2_dir}resources/logs/aws_ec2"
ssh -i "$KEY_PATH" $EC2_USER@"$instance_dns" "test -d ${ec2_dir}resources/logs/aws_ec2 && echo 'Logs directory exists.'"

echo "Ensuring the .tmp directory exists in the EC2 instance..."
ssh -i "$KEY_PATH" $EC2_USER@"$instance_dns" "mkdir -p ${ec2_dir}.tmp"
ssh -i "$KEY_PATH" $EC2_USER@"$instance_dns" "test -d ${ec2_dir}.tmp && echo '.tmp directory exists.'"