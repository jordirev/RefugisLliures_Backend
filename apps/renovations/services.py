"""
Escriptures de `renovations` (substitueixen el `RenovationController` de Firestore).

Tot dins `transaction.atomic`; les comprovacions de propietat són aquí (a més de la RLS) i es fan abans d'escriure.
Excepcions de domini en lloc de tuples: la vista les tradueix a HTTP. Els errors de la BD que són regles del domini
(`EXCLUDE` de solapaments, *trigger* de guarda de participants) es tradueixen per `constraint_name`, mai pel text.
"""
import logging
from typing import Optional

from django.db import IntegrityError, connection, transaction

from apps.core.db_errors import constraint_name, fk_checked_now
from apps.core.ids import parse_uuid
from apps.core.timezone_utils import get_madrid_today
from apps.notifications.messages import Event
from apps.notifications.services import notify
from apps.refuges import selectors as refuge_selectors
from apps.visits.models import VisitParticipant

from . import selectors
from .models import Renovation, RenovationExpelled, RenovationGroupLink, RenovationParticipant

logger = logging.getLogger(__name__)

OVERLAP_CONSTRAINT = 'renovations_no_overlap'
EXPELLED_CONSTRAINT = 'renovation_participants_not_expelled_ck'
CREATOR_CONSTRAINT = 'renovation_participants_not_creator_ck'

# FK diferides (§6.3) que s'han de comprovar a l'acte (`fk_checked_now`).
FK_REFUGE = 'activity.renovations_refuge_id_fk'
FK_PARTICIPANT_RENOVATION = 'activity.renovation_participants_renovation_id_fk'


class RefugeNotFound(Exception):
    """El refugi no existeix (inclou un ID que no és un UUID, com un ID antic de Firestore)."""


class RenovationNotFound(Exception):
    """La reforma no existeix (inclou un ID que no és un UUID)."""


class NotRenovationCreator(Exception):
    """Només el creador pot editar o esborrar la reforma (tampoc l'admin; una reforma anònima no té creador)."""


class InvalidDates(Exception):
    """`ini_date > fin_date` un cop combinades les dates noves amb les desades (M2)."""


class OverlappingRenovation(Exception):
    """Hi ha una altra reforma que se solapa al refugi; `.renovation` és la reforma en conflicte (pot ser `None`)."""

    def __init__(self, renovation=None):
        super().__init__('Hi ha una altra reforma que se solapa temporalment en aquest refugi')
        self.renovation = renovation


class CreatorCannotJoin(Exception):
    """El creador no pot ser participant de la seva reforma."""


class UserExpelled(Exception):
    """L'usuari ha estat expulsat de la reforma i no pot tornar a unir-s'hi."""


class AlreadyParticipant(Exception):
    """L'usuari ja és participant de la reforma."""


class NotAllowed(Exception):
    """Només el propi participant o el creador poden treure un participant."""


class NotAParticipant(Exception):
    """L'usuari que es vol treure no és participant."""


def _advisory_lock(key: str) -> None:
    """Bloqueig assessor de transacció: s'allibera al `COMMIT`/`ROLLBACK` i és compatible amb PgBouncer."""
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
    """UID del creador (`None` si és anònima); `RenovationNotFound` si la reforma no existeix. 1 consulta."""
    rows = list(Renovation.objects.filter(pk=pk).values_list('creator_id', flat=True))
    if not rows:
        raise RenovationNotFound()
    return rows[0]


def _overlap_error(refuge_id, ini_date, fin_date, exclude_id=None) -> OverlappingRenovation:
    """Error de solapament amb la reforma en conflicte (es rellegeix: ho ha detectat la BD)."""
    return OverlappingRenovation(selectors.find_overlapping(refuge_id, ini_date, fin_date, exclude_id))


def _notify(event: Event, renovation: Renovation, uids, **values) -> None:
    path = 'reformes' if event == Event.RENOVATION_CANCELLED else f'reforma/{renovation.pk}'
    notify(event, uids, path, refuge_id=renovation.refuge_id, dates=(renovation.ini_date, renovation.fin_date), **values)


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
    """
    Crea la reforma i el seu enllaç a la mateixa transacció (el *constraint trigger* diferit exigeix l'enllaç).
    `RefugeNotFound`, `OverlappingRenovation` (comprovació prèvia sota bloqueig; l'`EXCLUDE` de la BD hi és de reserva).
    """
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
    """
    Actualitza només els camps presents (`ini_date`, `fin_date`, `description`, `materials_needed`, `group_link`).
    Les dates noves es comparen amb les desades (M2): `InvalidDates` si `ini > fin`; `OverlappingRenovation` si
    se solapa amb una altra del refugi. `RenovationNotFound`, `NotRenovationCreator`.
    """
    pk = _renovation_pk(renovation_id)
    with transaction.atomic():
        if _creator_of(pk) != uid:
            raise NotRenovationCreator()
        # Bloqueig de la fila (només el creador hi arriba; per a un altre, `FOR UPDATE` no retornaria res sota RLS).
        renovation = Renovation.objects.select_for_update().filter(pk=pk).first()
        if renovation is None:               # esborrada entre la lectura i el bloqueig
            raise RenovationNotFound()
        ini_date = fields.get('ini_date', renovation.ini_date)
        fin_date = fields.get('fin_date', renovation.fin_date)
        if ini_date > fin_date:
            raise InvalidDates()
        previous_dates = (renovation.ini_date, renovation.fin_date)
        if (ini_date, fin_date) != previous_dates:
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


def _delete_and_notify(renovations) -> int:
    upcoming = list(selectors.annotated().filter(pk__in=renovations.values('pk'), fin_date__gte=get_madrid_today()))
    deleted = renovations.delete()[0]
    for renovation in upcoming:
        _notify(Event.RENOVATION_CANCELLED, renovation, renovation.participants_uids)
    return deleted


def delete_renovation(renovation_id, uid: str) -> None:
    """Esborra la reforma; la BD cascadeja participants, expulsats i enllaç. `RenovationNotFound`, `NotRenovationCreator`."""
    pk = _renovation_pk(renovation_id)
    with transaction.atomic():
        if _creator_of(pk) != uid:
            raise NotRenovationCreator()
        _delete_and_notify(Renovation.objects.filter(pk=pk))


def add_participant(renovation_id, uid: str) -> Renovation:
    """
    Afegeix `uid` com a participant (`INSERT ... ON CONFLICT DO NOTHING`: la PK resol la carrera, A3). Unir-se a una
    reforma ja acabada continua permès. `RenovationNotFound`, `CreatorCannotJoin`, `UserExpelled`, `AlreadyParticipant`.
    """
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
        _notify(Event.RENOVATION_JOINED, renovation, [renovation.creator_id], person_uid=uid)
        return renovation


def remove_participant(renovation_id, participant_uid: str, requester_uid: str) -> Renovation:
    """
    Treu un participant: ell mateix (surt, pot tornar) o el creador (l'expulsa: `DELETE` de participants + `INSERT`
    d'expulsats a la mateixa transacció). `RenovationNotFound`, `NotAllowed` (ni ell mateix ni el creador),
    `NotAParticipant` (no hi és: no es crea cap expulsió).
    """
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
    """
    Esborra les reformes vigents del creador (`fin_date >= avui de Madrid`; cascada a participants, expulsats i
    enllaç). Per a l'esborrat d'usuari (§8.4): s'executa al mateix *savepoint* que el `DELETE users.users`.
    Retorna quantes n'ha esborrat.
    """
    return _delete_and_notify(Renovation.objects.filter(creator_id=uid, fin_date__gte=get_madrid_today()))
