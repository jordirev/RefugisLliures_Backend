import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Iterable, Optional, Union

from django.db import connection, connections, transaction
from firebase_admin import messaging

from apps.accounts.models import UserPublicProfile
from apps.core.rls import system_context
from apps.refuges.models import Refuge

from .messages import ANDROID_CHANNEL, Event, format_dates, render
from .models import Kind, NotificationMute, PushDevice

logger = logging.getLogger(__name__)

MAX_DEVICES_PER_USER = 10
FCM_BATCH = 500

Uids = Iterable[Optional[str]]

_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='push')


def register_device(uid: str, token: str) -> None:
    with system_context(), connection.cursor() as cur:
        cur.execute('INSERT INTO users.push_devices (token, user_uid) VALUES (%s, %s) '
                    'ON CONFLICT (token) DO UPDATE SET user_uid = EXCLUDED.user_uid, seen_at = EXCLUDED.seen_at',
                    [token, uid])
        extra = PushDevice.objects.filter(user_id=uid).order_by('-seen_at', 'token')[MAX_DEVICES_PER_USER:]
        PushDevice.objects.filter(pk__in=[device.pk for device in extra]).delete()


def get_settings(uid: str) -> dict:
    muted = set(NotificationMute.objects.filter(user_id=uid).values_list('kind', flat=True))
    return {kind: kind not in muted for kind in Kind.values}


def update_settings(uid: str, changes: dict) -> dict:
    with transaction.atomic():
        NotificationMute.objects.filter(user_id=uid, kind__in=[k for k, on in changes.items() if on]).delete()
        NotificationMute.objects.bulk_create(
            [NotificationMute(user_id=uid, kind=k) for k, on in changes.items() if not on], ignore_conflicts=True)
        return get_settings(uid)


def notify(event: Event, uids: Union[Uids, Callable[[], Uids]], path: str, *, refuge_id=None, refuge_name: str = '',
           dates=None, person_uid: Optional[str] = None) -> None:
    """
    Envia l'avís després del `COMMIT` i fora de la petició: si Firebase falla o triga, l'acció de l'usuari no se'n
    ressent. `uids` pot ser una funció, que s'executa en segon pla i amb context de sistema. `path` és una ruta de
    `src/shell/navigation/linking.ts` de l'app: la pantalla que s'obre en tocar l'avís.
    """
    transaction.on_commit(lambda: _executor.submit(
        _deliver_in_background, event, uids, path, refuge_id=refuge_id, refuge_name=refuge_name, dates=dates,
        person_uid=person_uid), robust=True)


def _deliver_in_background(*args, **kwargs) -> None:
    try:
        deliver(*args, **kwargs)
    except Exception:
        logger.exception("No s'ha pogut enviar una notificació")
    finally:
        connections.close_all()


def deliver(event: Event, uids, path: str, *, refuge_id=None, refuge_name='', dates=None, person_uid=None) -> None:
    with system_context():
        recipients = {uid for uid in (uids() if callable(uids) else uids) if uid}
        muted = NotificationMute.objects.filter(kind=event.kind, user_id__in=recipients).values('user_id')
        devices = list(PushDevice.objects.filter(user_id__in=recipients).exclude(user_id__in=muted)
                       .values_list('token', 'user__language_id'))
        if not devices:
            return
        if refuge_id:
            refuge_name = Refuge.objects.filter(pk=refuge_id).values_list('name', flat=True).first() or refuge_name
        person = (UserPublicProfile.objects.filter(pk=person_uid).values_list('username', flat=True).first()
                  if person_uid else '')
    values = {'refuge': refuge_name, 'dates': format_dates(*dates) if dates else '', 'person': person or ''}
    _send(event, path, devices, values)


def _send(event: Event, path: str, devices: list, values: dict) -> None:
    gone = []
    for start in range(0, len(devices), FCM_BATCH):
        batch = devices[start:start + FCM_BATCH]
        responses = messaging.send_each([_message(event, path, token, language, values) for token, language in batch])
        for (token, _), response in zip(batch, responses.responses):
            if isinstance(response.exception, (messaging.UnregisteredError, messaging.SenderIdMismatchError)):
                gone.append(token)
            elif response.exception:
                logger.warning('Firebase ha rebutjat una notificació: %s', type(response.exception).__name__)
    if gone:
        with system_context():
            PushDevice.objects.filter(pk__in=gone).delete()


def _message(event: Event, path: str, token: str, language: str, values: dict) -> messaging.Message:
    title, body = render(event, language, **values)
    return messaging.Message(
        token=token,
        notification=messaging.Notification(title=title, body=body),
        data={'path': path, 'kind': event.kind.value},
        android=messaging.AndroidConfig(
            priority='high', notification=messaging.AndroidNotification(channel_id=ANDROID_CHANNEL)),
    )
