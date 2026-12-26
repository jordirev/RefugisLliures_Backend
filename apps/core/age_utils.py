from datetime import date, datetime
from typing import Optional, Union

from .timezone_utils import get_madrid_today


def _to_date(value: Union[date, datetime, str]) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return datetime.strptime(str(value), '%Y-%m-%d').date()


def is_old_enough(birth_date: Union[date, datetime, str], threshold: int, today: Optional[date] = None) -> bool:
    born = _to_date(birth_date)
    today = today or get_madrid_today()
    age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
    return age >= threshold
