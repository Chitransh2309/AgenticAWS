<#
.SYNOPSIS
    Publishes infra/cloudformation/iam-role-template.yaml to S3 and prints the
    HTTPS URL to put in CFN_TEMPLATE_URL (apps/api/.env, plan §1).

.DESCRIPTION
    The "Launch Stack" quick-create link built in
    apps/api/app/api/v1/connections.py::create_connection needs a
    publicly-readable templateURL, because the stack is launched from an end
    user's own AWS account/console -- not the backend's. This script creates
    the bucket if needed, uploads the template, and scopes public read access
    to only that one object (bucket policy on the specific key), not the
    whole bucket.

.PARAMETER BucketName
    S3 bucket to hold the template. Must be globally unique. Required.

.PARAMETER Region
    AWS region for the bucket. Defaults to $env:AWS_DEFAULT_REGION or ap-south-1.

.EXAMPLE
    ./scripts/publish_cfn_template.ps1 -BucketName agentic-aws-cfn-templates-12345
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$BucketName,

    [string]$Region = $(if ($env:AWS_DEFAULT_REGION) { $env:AWS_DEFAULT_REGION } else { "ap-south-1" }),

    [string]$TemplatePath = (Join-Path $PSScriptRoot "..\infra\cloudformation\iam-role-template.yaml"),

    [string]$Key = "iam-role-template.yaml"
)

$ErrorActionPreference = "Stop"

if (-not (Get-Command aws -ErrorAction SilentlyContinue)) {
    throw "AWS CLI not found on PATH. Install it first (winget install -e --id Amazon.AWSCLI) and run 'aws configure'."
}

if (-not (Test-Path $TemplatePath)) {
    throw "Template not found at $TemplatePath"
}

Write-Host "Checking for bucket $BucketName in $Region..."
$bucketExists = $true
try {
    aws s3api head-bucket --bucket $BucketName 2>$null
    if ($LASTEXITCODE -ne 0) { $bucketExists = $false }
} catch {
    $bucketExists = $false
}

if (-not $bucketExists) {
    Write-Host "Creating bucket $BucketName..."
    if ($Region -eq "us-east-1") {
        aws s3api create-bucket --bucket $BucketName --region $Region
    } else {
        aws s3api create-bucket --bucket $BucketName --region $Region `
            --create-bucket-configuration LocationConstraint=$Region
    }
    if ($LASTEXITCODE -ne 0) { throw "Bucket creation failed" }
}

Write-Host "Uploading $TemplatePath -> s3://$BucketName/$Key ..."
aws s3 cp $TemplatePath "s3://$BucketName/$Key" --content-type "application/x-yaml"
if ($LASTEXITCODE -ne 0) { throw "Upload failed" }

# Scope public read to only this object, not the whole bucket (same
# "never broader than the specific resource" rule the plan applies to
# s3_enable_static_hosting, §11.4.1).
Write-Host "Clearing block-public-access so the object-scoped policy below can take effect..."
aws s3api put-public-access-block --bucket $BucketName --public-access-block-configuration `
    BlockPublicAcls=false,IgnorePublicAcls=false,BlockPublicPolicy=false,RestrictPublicBuckets=false
if ($LASTEXITCODE -ne 0) { throw "put-public-access-block failed" }

$policy = @"
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "PublicReadCfnTemplate",
      "Effect": "Allow",
      "Principal": "*",
      "Action": "s3:GetObject",
      "Resource": "arn:aws:s3:::$BucketName/$Key"
    }
  ]
}
"@
$policyFile = Join-Path $env:TEMP "cfn-template-bucket-policy.json"
Set-Content -Path $policyFile -Value $policy -Encoding utf8

Write-Host "Applying object-scoped public-read bucket policy..."
aws s3api put-bucket-policy --bucket $BucketName --policy "file://$policyFile"
if ($LASTEXITCODE -ne 0) { throw "put-bucket-policy failed" }
Remove-Item $policyFile

$url = "https://$BucketName.s3.$Region.amazonaws.com/$Key"
Write-Host ""
Write-Host "Published. Set this in apps/api/.env:"
Write-Host "CFN_TEMPLATE_URL=$url"
