"""S3-compatible SeaweedFS client used by the API's private object store."""

from functools import lru_cache
from typing import Any

import boto3

from app.config import get_settings


class ObjectStoreConfigurationError(RuntimeError):
    """SeaweedFS S3 settings are incomplete."""


@lru_cache(maxsize=1)
def get_s3_client() -> Any:
    settings = get_settings()
    required = {
        "AWS_ACCESS_KEY_ID": settings.aws_access_key_id,
        "AWS_SECRET_ACCESS_KEY": settings.aws_secret_access_key,
        "AWS_ENDPOINT_URL_S3": settings.aws_endpoint_url_s3,
        "S3_BUCKET": settings.s3_bucket,
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise ObjectStoreConfigurationError(
            "SeaweedFS is not configured. Missing: " + ", ".join(missing)
        )

    return boto3.client(
        "s3",
        endpoint_url=settings.aws_endpoint_url_s3,
        aws_access_key_id=settings.aws_access_key_id,
        aws_secret_access_key=settings.aws_secret_access_key,
        region_name=settings.aws_default_region,
    )


def get_bucket() -> str:
    bucket = get_settings().s3_bucket
    if not bucket:
        raise ObjectStoreConfigurationError("S3_BUCKET is not configured.")
    return bucket
