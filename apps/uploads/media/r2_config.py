import os
from functools import lru_cache

import boto3
from botocore.config import Config


@lru_cache(maxsize=4)
def _build_client(access_key_id, secret_access_key, endpoint):
    """Client boto3 compartit pel procés (crear-ne un costa desenes de ms; és segur entre fils)."""
    return boto3.client(
        service_name='s3',
        endpoint_url=endpoint,
        aws_access_key_id=access_key_id,
        aws_secret_access_key=secret_access_key,
        region_name='auto',  # Cloudflare R2 uses 'auto' as region
        config=Config(
            signature_version='s3v4',
            s3={'addressing_style': 'path'},
            # 2 intents x (3 + 10) s < 30 s: el timeout de gunicorn i el d'inactivitat en transacció del rol `app`
            connect_timeout=3,
            read_timeout=10,
            retries={'total_max_attempts': 2},
        )
    )


def get_r2_client():
    """
    Client boto3 S3 per a Cloudflare R2. Les variables es llegeixen (i es validen) a cada crida; el client només es
    torna a crear si canvien.
    """
    r2_access_key_id = os.getenv("R2_ACCESS_KEY_ID")
    r2_secret_access_key = os.getenv("R2_SECRET_ACCESS_KEY")
    r2_endpoint = os.getenv("R2_ENDPOINT")

    if not all([r2_access_key_id, r2_secret_access_key, r2_endpoint, get_r2_bucket_name()]):
        raise ValueError("R2 configuration is incomplete. Please check environment variables.")

    return _build_client(r2_access_key_id, r2_secret_access_key, r2_endpoint)


def get_r2_bucket_name():
    """Retorna el nom del bucket R2."""
    return os.getenv("R2_BUCKET_NAME")
