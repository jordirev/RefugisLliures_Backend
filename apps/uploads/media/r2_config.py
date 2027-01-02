import hmac
import os
import time
from functools import lru_cache
from hashlib import sha256
from urllib.parse import quote, urlsplit

import boto3
from botocore.auth import S3SigV4QueryAuth
from botocore.awsrequest import AWSRequest
from botocore.config import Config
from botocore.credentials import Credentials


@lru_cache(maxsize=4)
def _build_client(access_key_id, secret_access_key, endpoint):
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
    r2_access_key_id = os.getenv("R2_ACCESS_KEY_ID")
    r2_secret_access_key = os.getenv("R2_SECRET_ACCESS_KEY")
    r2_endpoint = os.getenv("R2_ENDPOINT")

    if not all([r2_access_key_id, r2_secret_access_key, r2_endpoint, get_r2_bucket_name()]):
        raise ValueError("R2 configuration is incomplete. Please check environment variables.")

    return _build_client(r2_access_key_id, r2_secret_access_key, r2_endpoint)


def _botocore_get_url(key, expiration):
    request = AWSRequest('GET', f"{os.getenv('R2_ENDPOINT')}/{get_r2_bucket_name()}/{quote(key, safe='/~')}")
    credentials = Credentials(os.getenv('R2_ACCESS_KEY_ID'), os.getenv('R2_SECRET_ACCESS_KEY'))
    S3SigV4QueryAuth(credentials, 's3', 'auto', expires=expiration).add_auth(request)
    return request.url


@lru_cache(maxsize=8, typed=True)
def _path_signer(_second, access_key_id, secret_access_key, base, expiration):
    """
    Botocore signa una clau de mostra i la resta de claus del mateix segon en reaprofiten tot el que no és el camí.
    `None` si la mostra no surt idèntica: aleshores ho signa tot botocore.
    """
    sample = f'{base}mostra'
    auth = S3SigV4QueryAuth(Credentials(access_key_id, secret_access_key), 's3', 'auto', expires=expiration)
    request = AWSRequest('GET', sample)
    auth.add_auth(request)
    unsigned_url = request.url.rpartition('&X-Amz-Signature=')[0]
    path = urlsplit(sample).path
    canonical = auth.canonical_request(AWSRequest('GET', unsigned_url))
    if not (path.endswith('/mostra') and unsigned_url.startswith(f'{sample}?')
            and canonical.startswith(f'GET\n{path}\n')):
        return None

    query = unsigned_url[len(sample):]
    canonical_head = f"GET\n{path.removesuffix('mostra')}"
    canonical_tail = canonical[len(f'GET\n{path}'):]
    to_sign_head = auth.string_to_sign(request, '').rpartition('\n')[0]
    signing_key = f'AWS4{secret_access_key}'.encode()
    for part in (request.context['timestamp'][:8], 'auto', 's3', 'aws4_request'):
        signing_key = hmac.digest(signing_key, part.encode(), 'sha256')

    def sign(quoted_key):
        digest = sha256(f'{canonical_head}{quoted_key}{canonical_tail}'.encode()).hexdigest()
        signature = hmac.digest(signing_key, f'{to_sign_head}\n{digest}'.encode(), 'sha256').hex()
        return f'{base}{quoted_key}{query}&X-Amz-Signature={signature}'

    return sign if sign('mostra') == request.url else None


def url_signer(expiration):
    """Una funció que signa la lectura de cada clau amb la configuració i l'hora d'ara."""
    sign = _path_signer(int(time.time()), os.getenv('R2_ACCESS_KEY_ID'), os.getenv('R2_SECRET_ACCESS_KEY'),
                        f"{os.getenv('R2_ENDPOINT')}/{get_r2_bucket_name()}/", expiration)
    if sign is None:
        return lambda key: _botocore_get_url(key, expiration)
    return lambda key: sign(quote(key, safe='/~'))


def presigned_get_url(key, expiration):
    """El mateix enllaç que `client.generate_presigned_url('get_object', ...)`, amb molta menys CPU."""
    return url_signer(expiration)(key)


def get_r2_bucket_name():
    return os.getenv("R2_BUCKET_NAME")
