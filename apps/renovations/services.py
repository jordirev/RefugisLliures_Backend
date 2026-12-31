import logging
from datetime import timedelta
from typing import Optional

from django.db import IntegrityError, connection, transaction

from apps.core.db_errors import constraint_name, fk_checked_now
from apps.core.db_functions import TransactionNow
from apps.core.ids import parse_uuid
from apps.core.rls import system_context
from apps.core.timezone_utils import get_madrid_today
from apps.notifications.messages import Event
from apps.notifications.services import deliver, notify
from apps.refuges import selectors as refuge_selectors
from apps.visits.models import VisitParticipant

from . import selectors
from .models import Renovation, RenovationExpelled, RenovationGroupLink, RenovationParticipant

logger = logging.getLogger(__name__)

ERASED_TEXT = '-'
END_NOTICE_DAYS = 7

OVERLAP_CONSTRAINT = 'renovations_no_overlap'
EXPELLED_CONSTRAINT = 'renovation_participants_not_expelled_ck'
CREATOR_CONSTRAINT = 'renovation_participants_not_creator_ck'

FK_REFUGE = 'activity.renovations_refuge_id_fk'
FK_PARTICIPANT_RENOVATION = 'activity.renovation_participants_renovation_id_fk'


class RefugeNotFound(Exception):
    pass


class RenovationNotFound(Exception):
    pass


class NotRenovationCreator(Exception):
    pass


class InvalidDates(Exception):
    pass


class RenovationFinished(Exception):
    pass


class RenovationNotStarted(Exception):
    pass


class OverlappingRenovation(Exception):
    def __init__(self, renovation=None):
        super().__init__('Hi ha una altra reforma que se solapa temporalment en aquest refugi')
        self.renovation = renovation


class CreatorCannotJoin(Exception):
    pass


class UserExpelled(Exception):
    pass


class AlreadyParticipant(Exception):
    pass


class NotAllowed(Exception):
    pass


class NotAParticipant(Exception):
    pass


def _advisory_lock(key: str) -> None:
    with connection.cursor() as cur:
        cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', [key])


def _lock_refuge_calendar(refuge_pk) -> None:
    """
    Serialitza qui fixa dates de reformes al refugi; cal agafar-lo abans de `find_overlapping`. Sense ell, dos
    escriptors amb dates solapades escriuen la fila i s'esperen l'un a l'altre a la comprovació de l'`EXCLUDE`:
    interbloqueig i 500 en lloc de 409.
    """
    _advisory_lock(f'renovation-refuge:{refuge_pk}')


def _lock_member(renovation_pk, member_uid: str) -> None:
    """
    Bloqueig assessor (de transacció) per `(reforma, usuari)`: serialitza «unir-se» i «expulsar» el mateix usuari.
    Sense ell, un `INSERT ... ON CONFLICT DO NOTHING` que espera l'`DELETE` de l'expulsió es reprèn en acabar-la i
    deixa l'usuari alhora a participants i a expulsats (el *trigger* de guarda ja s'havia avaluat).
    """
    _advisory_lock(f'renovation-member:{renovation_pk}:{member_uid}')


def _renovation_pk(renovation_id):
    pk = parse_uuid(renovation_id)
    if pk is None:
        raise RenovationNotFound()
    return pk


def _creator_of(pk) -> Optional[str]:
    rows = list(Renovation.objects.filter(pk=pk).values_list('creator_id', flat=True))
    if not rows:
        raise RenovationNotFound()
    return rows[0]


def _overlap_error(refuge_id, ini_date, fin_date, exclude_id=None) -> OverlappingRenovation:
    return OverlappingRenovation(selectors.find_overlapping(refuge_id, ini_date, fin_date, exclude_id))


def _notify(event: Event, renovation: Renovation, uids, send=notify, **values) -> None:
    path = 'reformes' if event == Event.RENOVATION_CANCELLED else f'reforma/{renovation.pk}'
    send(event, uids, path, refuge_id=renovation.refuge_id, dates=(renovation.ini_date, renovation.fin_date), **values)


def _notify_visitors(renovation: Renovation, previous_dates=None) -> None:
    def visitors():
        during = VisitParticipant.objects.filter(
            refuge_id=renovation.refuge_id, visit_date__range=(renovation.ini_date, renovation.fin_date),
            visit_date__gte=get_madrid_today())
        if previous_dates:
            during = during.exclude(visit_date__range=previous_dates)
        already_know = {renovation.creator_id, *renovation.participants_uids}
        return set(during.values_list('user_id', flat=True)) - already_know

    _notify(Event.RENOVATION_ON_VISIT, renovation, visitors)


def create_renovation(uid: str, *, refuge_id, ini_date, fin_date, description: str, group_link: str,
                      materials_needed: Optional[str] = None) -> Renovation:
    pk = parse_uuid(refuge_id)
    if pk is None or not refuge_selectors.refuge_exists(pk):
        raise RefugeNotFound()
    with transaction.atomic():
        _lock_refuge_calendar(pk)
        overlap = selectors.find_overlapping(pk, ini_date, fin_date)
        if overlap is not None:
            raise OverlappingRenovation(overlap)
        try:
            with fk_checked_now({FK_REFUGE: RefugeNotFound}):
                renovation = Renovation.objects.create(
                    refuge_id=pk, creator_id=uid, ini_date=ini_date, fin_date=fin_date, description=description,
                    materials_needed=materials_needed)
                RenovationGroupLink.objects.create(renovation=renovation, group_link=group_link)
        except IntegrityError as exc:
            if constraint_name(exc) == OVERLAP_CONSTRAINT:
                raise _overlap_error(pk, ini_date, fin_date) from exc
            raise
        created = selectors.get_renovation(renovation.pk)
        _notify_visitors(created)
        return created


def update_renovation(renovation_id, uid: str, **fields) -> Renovation:
    pk = _renovation_pk(renovation_id)
    with transaction.atomic():
        if _creator_of(pk) != uid:
            raise NotRenovationCreator()
        renovation = Renovation.objects.select_for_update().filter(pk=pk).first()
        if renovation is None:
            raise RenovationNotFound()
        ini_date = fields.get('ini_date', renovation.ini_date)
        fin_date = fields.get('fin_date', renovation.fin_date)
        if ini_date > fin_date:
            raise InvalidDates()
        previous_dates = (renovation.ini_date, renovation.fin_date)
        if (ini_date, fin_date) != previous_dates:
            if has_ended(renovation):
                raise RenovationFinished()
            _lock_refuge_calendar(renovation.refuge_id)
            overlap = selectors.find_overlapping(renovation.refuge_id, ini_date, fin_date, exclude_id=pk)
            if overlap is not None:
                raise OverlappingRenovation(overlap)
        changed = [f for f in ('ini_date', 'fin_date', 'description', 'materials_needed') if f in fields]
        if changed:
            for name in changed:
                setattr(renovation, name, fields[name])
            try:
                with transaction.atomic():
                    renovation.save(update_fields=changed)
            except IntegrityError as exc:
                if constraint_name(exc) == OVERLAP_CONSTRAINT:
                    raise _overlap_error(renovation.refuge_id, ini_date, fin_date, exclude_id=pk) from exc
                raise
        if 'group_link' in fields:
            RenovationGroupLink.objects.filter(pk=pk).update(group_link=fields['group_link'])
        updated = selectors.get_renovation(pk)
        if (ini_date, fin_date) != previous_dates and fin_date >= get_madrid_today():
            _notify(Event.RENOVATION_DATES, updated, updated.participants_uids)
            _notify_visitors(updated, previous_dates)
        return updated


def has_ended(renovation: Renovation) -> bool:
    return renovation.finished_at is not None or renovation.fin_date < get_madrid_today()


def _people(renovation: Renovation) -> list:
    return [renovation.creator_id, *renovation.participants_uids]


def is_member(renovation: Renovation, uid: str) -> bool:
    return uid in _people(renovation)


def finish_renovation(renovation_id, uid: str) -> Renovation:
    pk = _renovation_pk(renovation_id)
    with transaction.atomic():
        if _creator_of(pk) != uid:
            raise NotRenovationCreator()
        renovation = Renovation.objects.select_for_update().filter(pk=pk).first()
        if renovation is None:
            raise RenovationNotFound()
        if has_ended(renovation):
            return selectors.get_renovation(pk)
        today = get_madrid_today()
        if renovation.ini_date > today:
            raise RenovationNotStarted()
        Renovation.objects.filter(pk=pk).update(fin_date=today, finished_at=TransactionNow())
        finished = selectors.get_renovation(pk)
        _notify(Event.RENOVATION_FINISHED, finished, _people(finished))
        return finished


def _close_ended(pk) -> bool:
    with system_context():
        if not Renovation.objects.select_for_update(skip_locked=True).filter(pk=pk, finished_at__isnull=True).exists():
            return False
        Renovation.objects.filter(pk=pk).update(finished_at=TransactionNow())
        renovation = selectors.get_renovation(pk)
        if renovation.fin_date >= get_madrid_today() - timedelta(days=END_NOTICE_DAYS):
            _notify(Event.RENOVATION_FINISHED, renovation, _people(renovation), send=deliver)
    return True


def close_ended_renovations() -> tuple[int, int]:
    """Tanca les que han passat de data i n'avisa. Si un avís falla, aquella queda oberta per a la propera vegada."""
    with system_context():
        pending = list(Renovation.objects.filter(finished_at__isnull=True, fin_date__lt=get_madrid_today())
                       .order_by('fin_date', 'id').values_list('pk', flat=True))
    closed = failed = 0
    for pk in pending:
        try:
            closed += _close_ended(pk)
        except Exception:
            logger.exception("No s'ha pogut tancar la reforma %s", pk)
            failed += 1
    return closed, failed


def _delete_and_notify(renovations) -> int:
    upcoming = list(selectors.annotated().filter(selectors.is_current(), pk__in=renovations.values('pk')))
    deleted = renovations.delete()[0]
    for renovation in upcoming:
        _notify(Event.RENOVATION_CANCELLED, renovation, renovation.participants_uids)
    return deleted


def delete_renovation(renovation_id, uid: str) -> None:
    pk = _renovation_pk(renovation_id)
    with transaction.atomic():
        if _creator_of(pk) != uid:
            raise NotRenovationCreator()
        _delete_and_notify(Renovation.objects.filter(pk=pk))


def add_participant(renovation_id, uid: str) -> Renovation:
    pk = _renovation_pk(renovation_id)
    with transaction.atomic():
        if _creator_of(pk) == uid:
            raise CreatorCannotJoin()
        _lock_member(pk, uid)
        try:
            with fk_checked_now({FK_PARTICIPANT_RENOVATION: RenovationNotFound}):
                with connection.cursor() as cur:
                    cur.execute('INSERT INTO activity.renovation_participants (renovation_id, user_uid) '
                                'VALUES (%s, %s) ON CONFLICT DO NOTHING', [pk, uid])
                    inserted = cur.rowcount
        except IntegrityError as exc:
            name = constraint_name(exc)
            if name == EXPELLED_CONSTRAINT:
                raise UserExpelled() from exc
            if name == CREATOR_CONSTRAINT:
                raise CreatorCannotJoin() from exc
            raise
        if not inserted:
            raise AlreadyParticipant()
        renovation = selectors.get_renovation(pk)
        if has_ended(renovation):
            raise RenovationFinished()
        _notify(Event.RENOVATION_JOINED, renovation, [renovation.creator_id], person_uid=uid)
        return renovation


def remove_participant(renovation_id, participant_uid: str, requester_uid: str) -> Renovation:
    pk = _renovation_pk(renovation_id)
    with transaction.atomic():
        creator = _creator_of(pk)
        is_self = requester_uid == participant_uid
        if not is_self and creator != requester_uid:
            raise NotAllowed()
        if '\x00' in participant_uid:        # PostgreSQL no admet NUL a `text`: no pot ser cap participant (no 500)
            raise NotAParticipant()
        if not is_self:
            # Expulsar: es bloqueja la reforma (només el creador hi arriba, la RLS d'UPDATE) *abans* de tocar els
            # participants. Així un `DELETE` concurrent de la reforma espera aquí i no es creua amb el nostre bloqueig
            # de la fila de participant (interbloqueig); si ja s'ha esborrat, 404.
            if not Renovation.objects.select_for_update(no_key=True).filter(pk=pk).values_list('pk').exists():
                raise RenovationNotFound()
            _lock_member(pk, participant_uid)
        removed = RenovationParticipant.objects.filter(renovation_id=pk, user_id=participant_uid).delete()[0]
        if not removed:
            raise NotAParticipant()
        if not is_self:
            RenovationExpelled.objects.create(renovation_id=pk, user_id=participant_uid)
        return selectors.get_renovation(pk)


def delete_current_by_creator(uid: str) -> int:
    return _delete_and_notify(Renovation.objects.filter(selectors.is_current(), creator_id=uid))


def clear_past_texts(uid: str) -> None:
    Renovation.objects.filter(selectors.is_ended(), creator_id=uid).update(
        description=ERASED_TEXT, materials_needed=None)
