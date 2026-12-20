#!/bin/bash

# Load environment variables
source ../load_env_vars.sh

# Check if key pair file exists
if [ ! -f "$KEY_PATH" ]; then
    echo "Key pair file not found: $KEY_PATH"
    exit 1
fi

# Check if the key pair exists
aws ec2 describe-key-pairs --key-names "$KEY_NAME" --region "$AWS_REGION" 2>&1
if [ $? -ne 0 ]; then
  exit 1
fi

# Check if the VPC exists
aws ec2 describe-vpcs --vpc-ids "$VPC_ID" --region "$AWS_REGION" 2>&1
if [ $? -ne 0 ]; then
  echo "Available VPCs in the region:"
  aws ec2 describe-vpcs --region "$AWS_REGION" --query "Vpcs[*].{ID:VpcId,Name:Tags[?Key=='Name']|[0].Value}" --output table
  exit 1
fi

# Check if the security group exists
security_group_id=$(aws ec2 describe-security-groups --filters Name=group-name,Values="$SG_NAME" --query "SecurityGroups[0].GroupId" --output text --region "$AWS_REGION" 2>/dev/null)
if [ -z "$security_group_id" ] || [ "$security_group_id" == "None" ]; then
  echo "Security group does not exist. Creating security group..."
  security_group_create=$(aws ec2 create-security-group --group-name "$SG_NAME" --description "$SG_DESCRIPTION" --vpc-id "$VPC_ID" --query "GroupId" --output text --region "$AWS_REGION" 2>&1)
  if [ $? -ne 0 ]; then
    echo "$security_group_create"
    exit 1
  fi
  security_group_id="$security_group_create"
  echo "Security group created with ID: $security_group_id"

  # Authorize security group ingress
  security_group_ingress=$(aws ec2 authorize-security-group-ingress --group-id "$security_group_id" --ip-permissions '{"IpProtocol":"tcp","FromPort":22,"ToPort":22,"IpRanges":[{"CidrIp":"0.0.0.0/0"}]}' --region "$AWS_REGION" 2>&1)
  if [ $? -ne 0 ]; then
    echo "$security_group_ingress"
    exit 1
  fi
  echo "Ingress rule added to security group $security_group_id"
else
  echo "Security group already exists with ID: $security_group_id"
fi





echo ""
echo "-------------------------------------------------------------------------------"
echo "Launching a free-tier EC2 instance with Amazon Linux in region '$AWS_REGION'"
echo "-------------------------------------------------------------------------------"

# Run the instance
instance_run=$(aws ec2 run-instances --image-id "$AMI_ID" --instance-type "$EC2_INSTANCE_TYPE" --key-name "$KEY_NAME" --network-interfaces "AssociatePublicIpAddress=true,DeviceIndex=0,Groups=[$security_group_id]" --credit-specification "CpuCredits=standard" --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$EC2_INSTANCE_NAME}]" --metadata-options "HttpEndpoint=enabled,HttpPutResponseHopLimit=2,HttpTokens=required" --private-dns-name-options "HostnameType=ip-name,EnableResourceNameDnsARecord=true,EnableResourceNameDnsAAAARecord=false" --count 1 --region "$AWS_REGION" --query "Instances[0].InstanceId" --output text 2>&1)
if [ $? -ne 0 ]; then
  echo "Failed to launch EC2 instance with AMI ID: $AMI_ID and instance type: $EC2_INSTANCE_TYPE"
  echo "$instance_run"
  exit 1
fi
instance_id="$instance_run"
echo "Launched instance with ID: $instance_id"


# Wait for the instance to be in running state
echo "Waiting for the instance to be in running state..."
aws ec2 wait instance-running --instance-ids "$instance_id" --region "$AWS_REGION"


# Get the public DNS of the instance
instance_dns=$(aws ec2 describe-instances --instance-ids "$instance_id" --region "$AWS_REGION" --query "Reservations[0].Instances[0].PublicDnsName" --output text)
echo "Instance Public DNS: $instance_dns"

# Upgrade the instance
echo "Upgrading the instance..."
ssh -i "$KEY_PATH" $EC2_USER@"$instance_dns" "sudo dnf upgrade -y"
ssh -i "$KEY_PATH" $EC2_USER@"$instance_dns" "sudo dnf update -y"
ssh -i "$KEY_PATH" $EC2_USER@"$instance_dns" "dnf upgrade --releasever=2023.6.20250303 -y"


# Install Python 3.11
echo "Installing Python 3.11..."
ssh -i "$KEY_PATH" $EC2_USER@"$instance_dns" "sudo dnf install python3.11 -y"
ssh -i "$KEY_PATH" $EC2_USER@"$instance_dns" "python3.11 -m --version || python3.11 -m ensurepip --upgrade || python3.11 -m pip install --upgrade pip"


# Create an AMI from the instance
ami_create=$(aws ec2 create-image --instance-id "$instance_id" --name "$AMI_NAME" --no-reboot --region "$AWS_REGION" --query "ImageId" --output text 2>&1)
if [ $? -ne 0 ]; then
  echo "Failed to create AMI from instance ID: $instance_id"
  echo "$ami_create"
  exit 1
fi
ami_id="$ami_create"
echo "AMI ID: $ami_id"


# Wait for the AMI to be available
aws ec2 wait image-available --image-ids "$ami_id" --region "$AWS_REGION"
echo "AMI $ami_id is now available"