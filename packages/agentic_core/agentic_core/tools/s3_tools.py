import json
import os
from pathlib import Path

from botocore.exceptions import ClientError
from pydantic import BaseModel

from agentic_core.tools.base import ToolContext, ToolResult, ToolSpec


class S3ListBucketsInput(BaseModel):
    pass


class S3ListObjectsInput(BaseModel):
    bucket: str
    prefix: str | None = None


class S3CreateBucketInput(BaseModel):
    bucket: str


class S3UploadFileInput(BaseModel):
    bucket: str
    key: str
    local_path: str


class S3UploadDirectoryInput(BaseModel):
    bucket: str
    prefix: str = ""
    local_dir: str


class S3EnableStaticHostingInput(BaseModel):
    bucket: str
    index_document: str = "index.html"
    error_document: str | None = None


class S3DeleteObjectInput(BaseModel):
    bucket: str
    key: str


class S3DeleteBucketInput(BaseModel):
    bucket: str
    force: bool = False  # if True, deletes every object in the bucket first (AWS refuses to delete a non-empty bucket otherwise)


def s3_list_buckets(ctx: ToolContext, params: S3ListBucketsInput) -> ToolResult:
    s3 = ctx.client("s3")
    try:
        response = s3.list_buckets()
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    buckets = [{"name": b["Name"], "creation_date": b["CreationDate"].isoformat()} for b in response["Buckets"]]
    return ToolResult(success=True, output={"buckets": buckets})


def s3_list_objects(ctx: ToolContext, params: S3ListObjectsInput) -> ToolResult:
    s3 = ctx.client("s3")
    try:
        kwargs = {"Bucket": params.bucket}
        if params.prefix:
            kwargs["Prefix"] = params.prefix
        response = s3.list_objects_v2(**kwargs)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    objects = [
        {"key": o["Key"], "size": o["Size"], "last_modified": o["LastModified"].isoformat()}
        for o in response.get("Contents", [])
    ]
    return ToolResult(success=True, output={"objects": objects})


def s3_create_bucket(ctx: ToolContext, params: S3CreateBucketInput) -> ToolResult:
    s3 = ctx.client("s3")
    try:
        if ctx.region == "us-east-1":
            s3.create_bucket(Bucket=params.bucket)
        else:
            s3.create_bucket(
                Bucket=params.bucket, CreateBucketConfiguration={"LocationConstraint": ctx.region}
            )
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(success=True, output={"bucket": params.bucket, "region": ctx.region})


def s3_upload_file(ctx: ToolContext, params: S3UploadFileInput) -> ToolResult:
    path = Path(params.local_path)
    if not path.is_file():
        return ToolResult(success=False, error=f"No such local file: {params.local_path}")
    s3 = ctx.client("s3")
    try:
        s3.put_object(Bucket=params.bucket, Key=params.key, Body=path.read_bytes())
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(success=True, output={"bucket": params.bucket, "key": params.key, "bytes": path.stat().st_size})


def s3_upload_directory(ctx: ToolContext, params: S3UploadDirectoryInput) -> ToolResult:
    root = Path(params.local_dir)
    if not root.is_dir():
        return ToolResult(success=False, error=f"No such local directory: {params.local_dir}")

    s3 = ctx.client("s3")
    uploaded = []
    try:
        for file_path in root.rglob("*"):
            if not file_path.is_file():
                continue
            relative_key = str(file_path.relative_to(root)).replace(os.sep, "/")
            key = f"{params.prefix.rstrip('/')}/{relative_key}" if params.prefix else relative_key
            s3.put_object(Bucket=params.bucket, Key=key, Body=file_path.read_bytes())
            uploaded.append(key)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"], output={"uploaded": uploaded})

    return ToolResult(success=True, output={"bucket": params.bucket, "uploaded": uploaded, "count": len(uploaded)})


def s3_enable_static_hosting(ctx: ToolContext, params: S3EnableStaticHostingInput) -> ToolResult:
    """Security-posture change, not an ordinary configuration write (plan
    §11.4.1) -- the bucket becomes genuinely public on the internet. This is
    why the ToolSpec below is always_approvable=False (hardened tier, plan
    §15), same as terminate/delete/restore-overwrite."""
    s3 = ctx.client("s3")
    website_config = {"IndexDocument": {"Suffix": params.index_document}}
    if params.error_document:
        website_config["ErrorDocument"] = {"Key": params.error_document}

    try:
        s3.put_bucket_website(Bucket=params.bucket, WebsiteConfiguration=website_config)
        s3.put_public_access_block(
            Bucket=params.bucket,
            PublicAccessBlockConfiguration={
                "BlockPublicAcls": False,
                "IgnorePublicAcls": False,
                "BlockPublicPolicy": False,
                "RestrictPublicBuckets": False,
            },
        )
        policy = {
            "Version": "2012-10-17",
            "Statement": [
                {
                    "Sid": "PublicReadGetObject",
                    "Effect": "Allow",
                    "Principal": "*",
                    "Action": "s3:GetObject",
                    "Resource": f"arn:aws:s3:::{params.bucket}/*",
                }
            ],
        }
        s3.put_bucket_policy(Bucket=params.bucket, Policy=json.dumps(policy))
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])

    url = f"http://{params.bucket}.s3-website-{ctx.region}.amazonaws.com"
    return ToolResult(success=True, output={"bucket": params.bucket, "url": url})


def s3_delete_object(ctx: ToolContext, params: S3DeleteObjectInput) -> ToolResult:
    s3 = ctx.client("s3")
    try:
        s3.delete_object(Bucket=params.bucket, Key=params.key)
    except ClientError as exc:
        return ToolResult(success=False, error=exc.response["Error"]["Message"])
    return ToolResult(success=True, output={"bucket": params.bucket, "key": params.key})


def s3_delete_bucket(ctx: ToolContext, params: S3DeleteBucketInput) -> ToolResult:
    """PERMANENTLY destroys the bucket and, if force=True, every object in
    it -- force defaults to False (AWS itself refuses to delete a non-empty
    bucket without it), so an accidental call against a bucket that still
    has data fails loudly instead of silently wiping it."""
    s3 = ctx.client("s3")
    deleted_objects = []
    try:
        if params.force:
            paginator = s3.get_paginator("list_objects_v2")
            for page in paginator.paginate(Bucket=params.bucket):
                keys = [{"Key": o["Key"]} for o in page.get("Contents", [])]
                if keys:
                    s3.delete_objects(Bucket=params.bucket, Delete={"Objects": keys})
                    deleted_objects.extend(k["Key"] for k in keys)
        s3.delete_bucket(Bucket=params.bucket)
    except ClientError as exc:
        return ToolResult(
            success=False, error=exc.response["Error"]["Message"], output={"deleted_objects": deleted_objects}
        )
    return ToolResult(success=True, output={"bucket": params.bucket, "deleted_objects": deleted_objects})


def register_s3_tools(registry) -> None:
    registry.register(
        ToolSpec(
            name="s3_list_buckets",
            description="List all S3 buckets in the connected AWS account.",
            input_model=S3ListBucketsInput,
            handler=s3_list_buckets,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="s3_list_objects",
            description="List objects in an S3 bucket, optionally filtered by key prefix.",
            input_model=S3ListObjectsInput,
            handler=s3_list_objects,
            requires_approval=False,
        )
    )
    registry.register(
        ToolSpec(
            name="s3_create_bucket",
            description="Create a new S3 bucket in the connected account/region.",
            input_model=S3CreateBucketInput,
            handler=s3_create_bucket,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="s3_upload_file",
            description="Upload a single local file to an S3 bucket.",
            input_model=S3UploadFileInput,
            handler=s3_upload_file,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="s3_upload_directory",
            description="Upload every file in a local directory (recursively) to an S3 bucket under an optional key prefix.",
            input_model=S3UploadDirectoryInput,
            handler=s3_upload_directory,
            requires_approval=True,
        )
    )
    registry.register(
        ToolSpec(
            name="s3_enable_static_hosting",
            description="Enable static website hosting on an S3 bucket and make it PUBLICLY READABLE over HTTP "
            "(disables all block-public-access settings and attaches a public-read bucket policy scoped to "
            "s3:GetObject only). Anyone with the URL can view every object in the bucket. Use only when the "
            "user has explicitly asked to host/publish a public website.",
            input_model=S3EnableStaticHostingInput,
            handler=s3_enable_static_hosting,
            requires_approval=True,
            always_approvable=False,
        )
    )
    registry.register(
        ToolSpec(
            name="s3_delete_object",
            description="PERMANENTLY delete a single object from an S3 bucket. This cannot be undone (unless "
            "the bucket has versioning enabled).",
            input_model=S3DeleteObjectInput,
            handler=s3_delete_object,
            requires_approval=True,
            always_approvable=False,
        )
    )
    registry.register(
        ToolSpec(
            name="s3_delete_bucket",
            description="PERMANENTLY delete an S3 bucket. Fails if the bucket still has objects in it unless "
            "force=True, which deletes every object first. This cannot be undone.",
            input_model=S3DeleteBucketInput,
            handler=s3_delete_bucket,
            requires_approval=True,
            always_approvable=False,
        )
    )
