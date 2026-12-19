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


# Check and install pip and the dependencies, and configure the AWS CLI
ssh -i "$KEY_PATH" "$EC2_USER@$instance_dns" "
set -e
echo \"Configuring the AWS CLI...\"
aws configure set aws_access_key_id $AWS_ACCESS_KEY_ID
aws configure set aws_secret_access_key $AWS_SECRET_ACCESS_KEY
aws configure set region $AWS_REGION
echo \"AWS CLI configured.\"

echo \"Updating packages...\"
if [ -f /etc/os-release ] && grep -qi \"amazon linux\" /etc/os-release; then
  sudo yum update -y
  sudo yum install python3-pip -y
else
  sudo apt update
  sudo apt install python3-pip -y
fi

echo \"Installing boto3...\"
python3 -m pip install --user boto3
"

echo "EC2 instance configuration completed."
