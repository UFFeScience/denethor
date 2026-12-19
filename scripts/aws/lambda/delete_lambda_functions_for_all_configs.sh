#!/bin/bash

# Load environment variables
source ../load_env_vars.sh


current_dir=$(dirname "$0")
echo -e "Deleting lambda functions for all configurations in region $AWS_REGION"
echo -e "Current directory: $current_dir"

# Iterate over function names
for function_name in "${LAMBDA_FUNCTION_NAMES[@]}"; do
  
  for memory_size in "${LAMBDA_MEMORY_SIZES[@]}"; do
    
    function_name_aws="${function_name}_${memory_size}"
    
    # Check if the function exists in AWS
    function_exists=$(aws lambda list-functions \
      --query "Functions[?FunctionName=='$function_name_aws'].FunctionName" \
      --region "$AWS_REGION" \
      --output text)
    
    if [ "$function_exists" == "$function_name_aws" ]; then
      "$current_dir"/delete_lambda_function.sh -f "$function_name_aws" -r "$AWS_REGION" -y || exit 1
    fi
  done
done