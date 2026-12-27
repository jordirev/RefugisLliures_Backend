import logging

from django.db import connection
from django.db.utils import Error as DatabaseError

logger = logging.getLogger(__name__)


def check_database() -> bool:
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
            cursor.fetchone()
        return True
    except DatabaseError as e:
        logger.error(f'Database health check failed: {type(e).__name__}')
        return False
    except Exception as e:
        logger.error(f'Database health check failed (inesperat): {type(e).__name__}')
        return False
