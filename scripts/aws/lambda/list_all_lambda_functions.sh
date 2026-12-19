#!/bin/bash

# Load environment variables
source ../load_env_vars.sh

echo "Listing all Lambda layers in region '$AWS_REGION'"

aws lambda list-layers --region "$AWS_REGION" --query "Layers[*].[LayerName,LatestMatchingVersion.Version,LatestMatchingVersion.Description,LatestMatchingVersion.CreatedDate]" --output table | (sort -k1)

echo "Listing all Lambda functions in region '$AWS_REGION'"

# List all Lambda functions in the specified region, sort them by LastModified, and print additional metadata to the console with headers
aws lambda list-functions --region "$AWS_REGION" --query "Functions[*].[FunctionName,Runtime,MemorySize,LastModified]" --output table | (sort -k1)