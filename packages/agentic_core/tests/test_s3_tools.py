import boto3
from moto import mock_aws

from agentic_core.tools.base import ToolContext
from agentic_core.tools.registry import ToolRegistry
from agentic_core.tools.s3_tools import (
    S3CreateBucketInput,
    S3DeleteBucketInput,
    S3DeleteObjectInput,
    S3EnableStaticHostingInput,
    S3ListBucketsInput,
    S3ListObjectsInput,
    S3UploadDirectoryInput,
    S3UploadFileInput,
    register_s3_tools,
    s3_create_bucket,
    s3_delete_bucket,
    s3_delete_object,
    s3_enable_static_hosting,
    s3_list_buckets,
    s3_list_objects,
    s3_upload_directory,
    s3_upload_file,
)


def _make_ctx(region: str = "us-east-1") -> ToolContext:
    return ToolContext(client=lambda s: boto3.client(s, region_name=region), account_id="123", region=region)


@mock_aws
def test_s3_bucket_and_upload_lifecycle(tmp_path):
    ctx = _make_ctx()

    assert s3_create_bucket(ctx, S3CreateBucketInput(bucket="my-bucket")).success

    (tmp_path / "index.html").write_text("hello")
    upload_result = s3_upload_file(
        ctx, S3UploadFileInput(bucket="my-bucket", key="index.html", local_path=str(tmp_path / "index.html"))
    )
    assert upload_result.success

    objects = s3_list_objects(ctx, S3ListObjectsInput(bucket="my-bucket"))
    assert objects.success
    assert {o["key"] for o in objects.output["objects"]} == {"index.html"}

    buckets = s3_list_buckets(ctx, S3ListBucketsInput())
    assert "my-bucket" in {b["name"] for b in buckets.output["buckets"]}


@mock_aws
def test_s3_upload_directory_preserves_relative_paths(tmp_path):
    ctx = _make_ctx()
    s3_create_bucket(ctx, S3CreateBucketInput(bucket="my-bucket"))

    (tmp_path / "sub").mkdir()
    (tmp_path / "index.html").write_text("root")
    (tmp_path / "sub" / "nested.txt").write_text("nested")

    result = s3_upload_directory(ctx, S3UploadDirectoryInput(bucket="my-bucket", local_dir=str(tmp_path)))
    assert result.success
    assert set(result.output["uploaded"]) == {"index.html", "sub/nested.txt"}


@mock_aws
def test_s3_enable_static_hosting_returns_website_url():
    ctx = _make_ctx()
    s3_create_bucket(ctx, S3CreateBucketInput(bucket="my-bucket"))

    result = s3_enable_static_hosting(ctx, S3EnableStaticHostingInput(bucket="my-bucket"))
    assert result.success
    assert result.output["url"] == "http://my-bucket.s3-website-us-east-1.amazonaws.com"


@mock_aws
def test_s3_delete_object(tmp_path):
    ctx = _make_ctx()
    s3_create_bucket(ctx, S3CreateBucketInput(bucket="my-bucket"))
    (tmp_path / "a.txt").write_text("x")
    s3_upload_file(ctx, S3UploadFileInput(bucket="my-bucket", key="a.txt", local_path=str(tmp_path / "a.txt")))

    result = s3_delete_object(ctx, S3DeleteObjectInput(bucket="my-bucket", key="a.txt"))
    assert result.success
    assert s3_list_objects(ctx, S3ListObjectsInput(bucket="my-bucket")).output["objects"] == []


@mock_aws
def test_s3_delete_bucket_fails_when_not_empty_without_force(tmp_path):
    ctx = _make_ctx()
    s3_create_bucket(ctx, S3CreateBucketInput(bucket="my-bucket"))
    (tmp_path / "a.txt").write_text("x")
    s3_upload_file(ctx, S3UploadFileInput(bucket="my-bucket", key="a.txt", local_path=str(tmp_path / "a.txt")))

    refused = s3_delete_bucket(ctx, S3DeleteBucketInput(bucket="my-bucket"))
    assert not refused.success

    forced = s3_delete_bucket(ctx, S3DeleteBucketInput(bucket="my-bucket", force=True))
    assert forced.success
    assert forced.output["deleted_objects"] == ["a.txt"]
    assert "my-bucket" not in {b["name"] for b in s3_list_buckets(ctx, S3ListBucketsInput()).output["buckets"]}


def test_s3_destructive_tools_are_hardened_tier():
    registry = ToolRegistry()
    register_s3_tools(registry)
    assert registry.get("s3_delete_object").always_approvable is False
    assert registry.get("s3_delete_bucket").always_approvable is False
