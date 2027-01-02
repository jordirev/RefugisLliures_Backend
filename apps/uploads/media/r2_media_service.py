import uuid
import logging
from datetime import datetime
from typing import Callable, Dict, Iterator, List, Optional, Tuple
from botocore.exceptions import BotoCoreError, ClientError
from .r2_config import get_r2_client, get_r2_bucket_name, presigned_get_url, url_signer

logger = logging.getLogger(__name__)

# `ClientError` = R2 respon amb un error; `BotoCoreError` = xarxa (connexió, timeout). Cap deriva de l'altra.
R2_ERRORS = (ClientError, BotoCoreError)
PRESIGN_SECONDS = 3600
DELETE_BATCH_SIZE = 1000        # màxim de claus per petició de DeleteObjects


class R2MediaService:
    def __init__(self, base_path: str):
        self.base_path = base_path
        self.client = get_r2_client()
        self.bucket_name = get_r2_bucket_name()
    
    def generate_presigned_url(self, key: str, expiration: int = PRESIGN_SECONDS) -> str:
        return presigned_get_url(key, expiration)
    
    def delete_file(self, key: str) -> bool:
        try:
            self.client.delete_object(
                Bucket=self.bucket_name,
                Key=key
            )
            logger.info(f"Fitxer eliminat correctament: {key}")
            return True
        except R2_ERRORS as e:
            logger.error(f"Error eliminant fitxer de R2: {str(e)}")
            return False

    def delete_files(self, keys: List[str]) -> Dict[str, List[str]]:
        deleted, failed = [], []
        for start in range(0, len(keys), DELETE_BATCH_SIZE):
            batch = keys[start:start + DELETE_BATCH_SIZE]
            try:
                response = self.client.delete_objects(
                    Bucket=self.bucket_name,
                    Delete={'Objects': [{'Key': key} for key in batch], 'Quiet': True},
                )
            except R2_ERRORS as e:
                logger.error(f"Error eliminant fitxers de R2: {str(e)}")
                failed += keys[start:]
                break
            errors = {error.get('Key') for error in response.get('Errors', [])}
            deleted += [key for key in batch if key not in errors]
            failed += [key for key in batch if key in errors]
        return {'deleted': deleted, 'failed': failed}

    def delete_best_effort(self, keys: List[str], what: str) -> None:
        try:
            failed = self.delete_files(keys)['failed']
        except Exception:
            logger.exception("Error inesperat esborrant fitxers de R2 (%s)", what)
            failed = keys
        if failed:
            logger.warning("Fitxers orfes a R2 (%s): %s", what, failed)

    def build_media_key(self, entity_id: str, extension: str, suffix: str = '', media_id: Optional[str] = None) -> str:
        media_id = media_id or str(uuid.uuid4())
        if extension and not extension.startswith('.'):
            extension = f".{extension}"
        return f"{self.base_path}/{entity_id}/{media_id}{suffix}{extension}"

    def list_files(self, prefix: str) -> Iterator[Tuple[str, datetime]]:
        for page in self.client.get_paginator('list_objects_v2').paginate(Bucket=self.bucket_name, Prefix=prefix):
            for item in page.get('Contents', []):
                yield item['Key'], item['LastModified']

    def generate_presigned_put_url(self, key: str, content_type: str, content_length: int,
                                   expiration: int = 600) -> str:
        try:
            return self.client.generate_presigned_url(
                'put_object',
                Params={
                    'Bucket': self.bucket_name,
                    'Key': key,
                    'ContentType': content_type,
                    'ContentLength': int(content_length),
                },
                ExpiresIn=expiration,
                HttpMethod='PUT',
            )
        except ClientError as e:
            logger.error(f"Error generant URL PUT prefirmada: {str(e)}")
            raise Exception(f"Error generant URL PUT prefirmada: {str(e)}")

    def head_object(self, key: str) -> Optional[Dict]:
        try:
            response = self.client.head_object(Bucket=self.bucket_name, Key=key)
            return {
                'size': int(response.get('ContentLength', 0)),
                'content_type': response.get('ContentType'),
            }
        except ClientError as e:
            code = str(e.response.get('Error', {}).get('Code', ''))
            if code in ('404', 'NoSuchKey', 'NotFound'):
                return None
            logger.error(f"Error fent HEAD de {key}: {str(e)}")
            raise

    def get_object_bytes(self, key: str, max_bytes: Optional[int] = None) -> Optional[bytes]:
        try:
            response = self.client.get_object(Bucket=self.bucket_name, Key=key)
            body = response['Body']
            if max_bytes is not None:
                return body.read(max_bytes + 1)
            return body.read()
        except ClientError as e:
            code = str(e.response.get('Error', {}).get('Code', ''))
            if code in ('404', 'NoSuchKey', 'NotFound'):
                return None
            logger.error(f"Error descarregant {key}: {str(e)}")
            raise

    def put_bytes(self, key: str, data: bytes, content_type: str) -> None:
        try:
            self.client.put_object(
                Bucket=self.bucket_name,
                Key=key,
                Body=data,
                ContentType=content_type,
                CacheControl='private, max-age=31536000, immutable',
            )
            logger.info(f"Fitxer pujat correctament: {key}")
        except ClientError as e:
            logger.error(f"Error pujant {key} a R2: {str(e)}")
            raise Exception(f"Error pujant fitxer: {str(e)}")

    def copy_object(self, source_key: str, dest_key: str) -> bool:
        try:
            self.client.copy_object(
                Bucket=self.bucket_name,
                Key=dest_key,
                CopySource={'Bucket': self.bucket_name, 'Key': source_key},
            )
            return True
        except R2_ERRORS as e:
            logger.error(f"Error copiant {source_key} a {dest_key}: {str(e)}")
            return False


def get_refugi_media_service() -> R2MediaService:
    return R2MediaService('refugis-lliures')


def get_user_avatar_service() -> R2MediaService:
    return R2MediaService('users-avatars')


def presigner() -> Callable[[str], str]:
    """Com `presign`, però llegeix la configuració un sol cop per a tots els enllaços d'una resposta."""
    get_r2_client()
    return url_signer(PRESIGN_SECONDS)


def presign(key: str) -> str:
    return get_refugi_media_service().generate_presigned_url(key)


QUARANTINE_PREFIX = 'quarantine'
MODERATION_HOLD_PREFIX = 'moderation-hold'


def quarantine_key(upload_id: str) -> str:
    return f"{QUARANTINE_PREFIX}/{upload_id}"


def moderation_hold_key(original_key: str) -> str:
    return f"{MODERATION_HOLD_PREFIX}/{original_key}"
