"""
R2 Media Service - Servei per gestionar la pujada, obtenció i eliminació de mitjans al bucket R2 de Cloudflare.
"""
import uuid
import logging
from typing import List, Optional, Dict
from botocore.exceptions import BotoCoreError, ClientError
from .r2_config import get_r2_client, get_r2_bucket_name

logger = logging.getLogger(__name__)

# `ClientError` = R2 respon amb un error; `BotoCoreError` = xarxa (connexió, timeout). Cap deriva de l'altra.
R2_ERRORS = (ClientError, BotoCoreError)
DELETE_BATCH_SIZE = 1000        # màxim de claus per petició de DeleteObjects


class R2MediaService:
    """Mitjans al bucket R2. `base_path` és el prefix de les claus noves (`{base_path}/{entity_id}/{uuid}.{ext}`)."""

    def __init__(self, base_path: str):
        self.base_path = base_path
        self.client = get_r2_client()
        self.bucket_name = get_r2_bucket_name()
    
    def generate_presigned_url(self, key: str, expiration: int = 3600) -> str:
        """
        Genera una URL prefirmada per accedir a un fitxer.
        
        Args:
            key: Path del fitxer al bucket
            expiration: Temps d'expiració en segons (per defecte 1 hora)
        
        Returns:
            URL prefirmada per accedir al fitxer
        """
        try:
            url = self.client.generate_presigned_url(
                'get_object',
                Params={
                    'Bucket': self.bucket_name,
                    'Key': key
                },
                ExpiresIn=expiration
            )
            return url
        except ClientError as e:
            logger.error(f"Error generant URL prefirmada: {str(e)}")
            raise Exception(f"Error generant URL prefirmada: {str(e)}")
    
    def delete_file(self, key: str) -> bool:
        """Elimina un fitxer. Retorna `False` (no llança) si R2 falla, també per un error de xarxa."""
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
        """
        Elimina fitxers en lots (`DeleteObjects`): `{'deleted': [...], 'failed': [...]}`, sense llançar. Si una petició
        falla no es fan les següents (qui crida pot tenir files bloquejades): les claus restants són `failed`.
        """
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
        """Neteja que no ha de fer fallar l'operació: mai llança; els fitxers que quedin orfes surten al log."""
        try:
            failed = self.delete_files(keys)['failed']
        except Exception:
            logger.exception("Error inesperat esborrant fitxers de R2 (%s)", what)
            failed = keys
        if failed:
            logger.warning("Fitxers orfes a R2 (%s): %s", what, failed)

    # ------------------------------------------------------------------
    # Pujada directa (presigned PUT) i post-procés
    # ------------------------------------------------------------------

    def build_media_key(self, entity_id: str, extension: str, suffix: str = '', media_id: Optional[str] = None) -> str:
        """
        Construeix una clau UUID dins de `base_path`.
        Ex: refugis-lliures/{id}/{uuid}.webp, refugis-lliures/{id}/{uuid}_thumb.webp
        """
        media_id = media_id or str(uuid.uuid4())
        if extension and not extension.startswith('.'):
            extension = f".{extension}"
        return f"{self.base_path}/{entity_id}/{media_id}{suffix}{extension}"

    def generate_presigned_put_url(self, key: str, content_type: str, content_length: int,
                                   expiration: int = 600) -> str:
        """
        Genera una URL PUT prefirmada. Es signen Content-Type i Content-Length, de manera
        que R2 rebutja una pujada amb un altre tipus o una altra mida.

        Raises:
            Exception: si no es pot generar
        """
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
        """
        Retorna {'size': int, 'content_type': str} o None si l'objecte no existeix.

        Raises:
            ClientError: errors diferents de 404
        """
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
        """
        Descarrega un objecte. Si max_bytes està definit es llegeixen com a molt
        max_bytes + 1 bytes (el caller detecta "massa gran"). None si no existeix.
        """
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
        """
        Puja bytes ja processats a una clau concreta.

        Raises:
            Exception: si falla la pujada
        """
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
        """Copia un objecte dins del bucket. Retorna True/False (no llança)."""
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
    """Mitjans de refugis i d'experiències: `refugis-lliures/{refuge_id}/{uuid}.{ext}` (+ `{uuid}_thumb.webp`)."""
    return R2MediaService('refugis-lliures')


def get_user_avatar_service() -> R2MediaService:
    """Avatars: `users-avatars/{uid}/{uuid}.webp`."""
    return R2MediaService('users-avatars')


def presign(key: str) -> str:
    """URL prefirmada (1 h) d'un mitjà publicat. El client d'R2 només cal si hi ha alguna clau per signar."""
    return get_refugi_media_service().generate_presigned_url(key)


QUARANTINE_PREFIX = 'quarantine'
MODERATION_HOLD_PREFIX = 'moderation-hold'


def quarantine_key(upload_id: str) -> str:
    """Clau temporal d'una pujada directa (lifecycle de R2: 1 dia)."""
    return f"{QUARANTINE_PREFIX}/{upload_id}"


def moderation_hold_key(original_key: str) -> str:
    """Clau d'evidència retinguda per moderació (accés restringit)."""
    return f"{MODERATION_HOLD_PREFIX}/{original_key}"
