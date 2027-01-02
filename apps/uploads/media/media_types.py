from dataclasses import dataclass
from typing import Optional

MB = 1024 * 1024
IMAGE_MAX_BYTES = 15 * MB
VIDEO_MAX_BYTES = 50 * MB

MEDIA_TYPE_IMAGE = 'image'
MEDIA_TYPE_VIDEO = 'video'

ALLOWED_IMAGE_CONTENT_TYPES = ('image/jpeg', 'image/png', 'image/webp', 'image/heic', 'image/heif')
ALLOWED_VIDEO_CONTENT_TYPES = ('video/mp4', 'video/quicktime', 'video/webm')
CONTENT_TYPE_ALIASES = {'image/jpg': 'image/jpeg', 'image/pjpeg': 'image/jpeg'}

REASON_MISSING_OBJECT = 'missing_object'
REASON_TOO_LARGE = 'too_large'
REASON_INVALID_TYPE = 'invalid_type'
REASON_PROCESSING_ERROR = 'processing_error'
REASON_MODERATION_BLOCKED = 'moderation_blocked'
REASON_RETRY_LATER = 'retry_later'
FAILURE_REASONS = (REASON_MISSING_OBJECT, REASON_TOO_LARGE, REASON_INVALID_TYPE,
                   REASON_PROCESSING_ERROR, REASON_MODERATION_BLOCKED, REASON_RETRY_LATER)


class MediaRejected(Exception):
    def __init__(self, reason: str, message: str = ''):
        super().__init__(message or reason)
        self.reason = reason


@dataclass
class ProcessedMedia:
    media_type: str
    content_type: str
    extension: str
    main_bytes: bytes
    thumb_bytes: Optional[bytes]
    width: int
    height: int
    blurhash: Optional[str]
    taken_at: Optional[str]
    sha256: str
    phash: Optional[str]

    @property
    def size(self) -> int:
        return len(self.main_bytes)


def normalize_content_type(content_type: Optional[str]) -> str:
    ct = (content_type or '').split(';')[0].strip().lower()
    return CONTENT_TYPE_ALIASES.get(ct, ct)


def kind_for_content_type(content_type: Optional[str]) -> Optional[str]:
    ct = normalize_content_type(content_type)
    if ct in ALLOWED_IMAGE_CONTENT_TYPES:
        return MEDIA_TYPE_IMAGE
    if ct in ALLOWED_VIDEO_CONTENT_TYPES:
        return MEDIA_TYPE_VIDEO
    return None


def max_bytes_for_kind(kind: str) -> int:
    return VIDEO_MAX_BYTES if kind == MEDIA_TYPE_VIDEO else IMAGE_MAX_BYTES
