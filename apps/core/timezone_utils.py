from datetime import date, datetime
from zoneinfo import ZoneInfo

from django.utils import timezone

MADRID_TZ = 'Europe/Madrid'


def get_madrid_timezone():
    return ZoneInfo(MADRID_TZ)


def get_madrid_now():
    return timezone.now().astimezone(get_madrid_timezone())


def get_madrid_today():
    return get_madrid_now().date()


def make_madrid_aware(value: datetime) -> datetime:
    if timezone.is_naive(value):
        return value.replace(tzinfo=get_madrid_timezone())
    return value


def isoformat_madrid(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(get_madrid_timezone()).isoformat()
    return value.isoformat() if isinstance(value, date) else str(value)
