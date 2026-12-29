import logging
from datetime import timedelta
from typing import Optional

from django.contrib.gis.db.models.functions import Distance
from django.contrib.gis.geos import Point
from django.contrib.gis.measure import D
from django.db import IntegrityError, transaction

from apps.uploads.media import r2_media_service
from apps.core.timezone_utils import get_madrid_timezone
from apps.core.db_errors import constraint_name
from apps.core.db_functions import TransactionNow
from apps.core.ids import parse_uuid
from apps.core.rls import system_context
from apps.idempotency.models import IdempotencyKey
from apps.notifications.messages import Event
from apps.notifications.services import notify
from apps.refuges import elevation, selectors as refuge_selectors
from apps.refuges.models import Refuge, RefugeAmenities, RefugeLink, RefugeMedia
from apps.refuges.serializers import RefugiSerializer, refuge_to_dict
from apps.refuges.translations import BASE_LANGUAGE

from .models import Action, RefugeProposal, Status
from .serializers import MAX_ALTITUDE, MAX_LINKS

logger = logging.getLogger(__name__)

DELETED_REASON = 'refuge has been deleted'
DUPLICATE_RADIUS_M = 500
MAX_DUPLICATES = 20
PLACE_RADIUS_M = 5000
CHECK_PERIOD = timedelta(days=7)
REVIEWED = (Status.APPROVED, Status.REJECTED)


class RefugeNotFound(Exception):
    pass


class ProposalNotFound(Exception):
    pass


class ProposalAlreadyReviewed(Exception):
    def __init__(self, status):
        super().__init__(f'Proposal is already {status}')
        self.status = status


class ProposalAlreadyConfirmed(Exception):
    pass


class ProposalPending(Exception):
    pass


class LinkAlreadyUsed(Exception):
    pass


class PossibleDuplicates(Exception):
    def __init__(self, duplicates):
        super().__init__('Possible duplicate refuges')
        self.duplicates = duplicates


class MediaStorageError(Exception):
    pass


def _snapshot(refuge: Refuge, language: str) -> dict:
    return dict(RefugiSerializer(refuge_to_dict(refuge, language=language)).data)


def _point(coord: dict) -> Point:
    return Point(coord['long'], coord['lat'], srid=4326)


def find_possible_duplicates(payload: dict) -> list:
    point = _point(payload['coord'])
    queryset = refuge_selectors.filter_name_similar(Refuge.objects.all(), payload['name'].strip())
    # `ST_DWithin` (amb 1 m de marge) usa l'índex GiST; el tall exacte és `ST_Distance <= 500` (a la vora, `ST_DWithin` i
    # `ST_Distance` poden discrepar en 1e-13 m).
    rows = (queryset.filter(coord__dwithin=(point, D(m=DUPLICATE_RADIUS_M + 1)))
            .annotate(distance=Distance('coord', point)).filter(distance__lte=D(m=DUPLICATE_RADIUS_M))
            .order_by('distance', 'id').values_list('id', 'name', 'distance')[:MAX_DUPLICATES])
    return [{'id': str(pk), 'name': name, 'distance_m': round(distance.m)} for pk, name, distance in rows]


def _missing_place(payload: dict) -> dict:
    typed = {key: payload[key] for key in ('region', 'departement') if payload.get(key)}
    if len(typed) == 2:
        return {}
    nearest = refuge_selectors.nearest_place(_point(payload['coord']), PLACE_RADIUS_M)
    found = {key: value for key, value in zip(('region', 'departement'), nearest or ()) if value}
    if any(value.casefold() != found.get(key, '').casefold() for key, value in typed.items()):
        return {}
    return {key: value for key, value in found.items() if key not in typed}


def _missing_altitude(payload: dict) -> dict:
    if payload.get('altitude') is not None:
        return {}
    try:
        metres = elevation.get_elevation(payload['coord']['lat'], payload['coord']['long'])
    except elevation.ElevationUnavailable:
        return {}
    return {'altitude': metres} if metres is not None and 0 <= metres <= MAX_ALTITUDE else {}


def _missing_fields(payload: dict) -> list:
    return [key for key in ('region', 'departement', 'altitude') if payload.get(key) in (None, '')]


def create_proposal(*, creator_uid: str, action: str, refuge_id=None, payload: Optional[dict] = None,
                    comment: Optional[str] = None, language: str = BASE_LANGUAGE,
                    complete_missing: bool = False) -> RefugeProposal:
    snapshot, status, missing = None, Status.PENDING, None
    if action == Action.CREATE:
        duplicates = find_possible_duplicates(payload)
        if duplicates:
            raise PossibleDuplicates(duplicates)
        missing = (complete_missing and _missing_fields(payload)) or None
        if missing:
            payload = {**payload, **_missing_place(payload), **_missing_altitude(payload)}
            status = Status.TO_CHECK
        refuge_id = None
    else:
        refuge = refuge_selectors.get_refuge(refuge_id)
        if refuge is None:
            raise RefugeNotFound('Refuge does not exists')
        refuge_id, snapshot = refuge.pk, _snapshot(refuge, language)
        if action == Action.DELETE:
            payload = None
    try:
        with transaction.atomic():
            proposal = RefugeProposal.objects.create(
                creator_id=creator_uid, action=action, status=status, refuge_id=refuge_id, payload=payload,
                refuge_snapshot=snapshot, comment=comment, fields_to_check=missing)
    except IntegrityError as exc:
        if constraint_name(exc) == 'refuge_proposals_refuge_id_fk':
            raise RefugeNotFound('Refuge does not exists') from exc
        raise
    if status == Status.TO_CHECK:
        notify(Event.PROPOSAL_TO_CHECK, [creator_uid], f'proposta/{proposal.pk}', refuge_name=payload['name'])
    return proposal


def confirm_proposal(*, proposal_id, creator_uid: str, payload: dict, **changes) -> RefugeProposal:
    with transaction.atomic():
        proposal = _lock_own(proposal_id, creator_uid)
        if proposal.status != Status.TO_CHECK:
            raise ProposalAlreadyConfirmed('Proposal is already confirmed')
        before, proposal.payload = proposal.payload, {**proposal.payload, **payload}
        if any(proposal.payload[key] != before[key] for key in ('name', 'coord')):
            duplicates = find_possible_duplicates(proposal.payload)
            if duplicates:
                raise PossibleDuplicates(duplicates)
        proposal.comment = changes.get('comment', proposal.comment)
        proposal.status = Status.PENDING
        with system_context():
            proposal.save(update_fields=['payload', 'comment', 'status'])
    return proposal


def release_unchecked() -> int:
    with system_context():
        return RefugeProposal.objects.filter(
            status=Status.TO_CHECK, created_at__lte=TransactionNow() - CHECK_PERIOD).update(status=Status.PENDING)


def _lock_pending(proposal_id) -> RefugeProposal:
    pk = parse_uuid(proposal_id)
    if pk is None:
        raise ProposalNotFound('Proposal not found')
    proposal = RefugeProposal.objects.select_for_update().filter(pk=pk, status=Status.PENDING).first()
    if proposal is not None:
        return proposal
    current = RefugeProposal.objects.filter(pk=pk).values_list('status', flat=True).first()
    if current in (None, Status.PENDING, Status.TO_CHECK):
        raise ProposalNotFound('Proposal not found')
    raise ProposalAlreadyReviewed(current)


def _lock_own(proposal_id, creator_uid: str) -> RefugeProposal:
    pk = parse_uuid(proposal_id)
    if pk is None or not creator_uid:
        raise ProposalNotFound('Proposal not found')
    # `FOR UPDATE` també demana la política d'`UPDATE`, que el creador no té.
    with system_context():
        proposal = RefugeProposal.objects.select_for_update().filter(pk=pk, creator_id=creator_uid).first()
    if proposal is None:
        raise ProposalNotFound('Proposal not found')
    return proposal


def _forget_submission(proposal: RefugeProposal) -> None:
    IdempotencyKey.objects.filter(user_id=proposal.creator_id, response_body__id=str(proposal.pk)).delete()


def cancel_proposal(*, proposal_id, creator_uid: str) -> None:
    with transaction.atomic():
        proposal = _lock_own(proposal_id, creator_uid)
        if proposal.status in REVIEWED:
            raise ProposalAlreadyReviewed(proposal.status)
        deleted, _ = RefugeProposal.objects.filter(pk=proposal.pk).delete()
        if not deleted:
            raise ProposalNotFound('Proposal not found')
        _forget_submission(proposal)


def remove_proposal(*, proposal_id, creator_uid: str) -> None:
    with transaction.atomic():
        proposal = _lock_own(proposal_id, creator_uid)
        if proposal.status == Status.APPROVED:
            raise ProposalAlreadyReviewed(proposal.status)
        if proposal.status != Status.REJECTED:
            raise ProposalPending('Proposal is still pending')
        with system_context():
            RefugeProposal.objects.filter(pk=proposal.pk).update(creator=None, comment=None)
        _forget_submission(proposal)


def _notify_review(event: Event, proposal: RefugeProposal, reviewer_uid: str) -> None:
    if proposal.creator_id != reviewer_uid:
        name = (proposal.refuge_snapshot or proposal.payload or {}).get('name') or ''
        notify(event, [proposal.creator_id], f'proposta/{proposal.pk}', refuge_name=name)


def _madrid_date(instant):
    return instant.astimezone(get_madrid_timezone()).date()


def _blank_to_none(value):
    return value or None


def _refuge_columns(payload: dict) -> dict:
    columns = {}
    for key in ('name', 'altitude', 'places'):
        if key in payload:
            columns[key] = payload[key]
    if 'type' in payload:
        columns['type_id'] = payload['type']
    if 'coord' in payload:
        columns['coord'] = _point(payload['coord'])
    if 'description' in payload:
        columns['description'] = payload['description'] or ''
    for key in ('region', 'departement'):
        if key in payload:
            columns[key] = _blank_to_none(payload[key])
    if payload.get('condition') is not None:
        columns.update(condition=float(payload['condition']), num_contributed_conditions=1,
                       condition_reset_at=TransactionNow())
    return columns


def _amenity_flags(info_comp: dict) -> dict:
    return {field: bool(info_comp.get(field)) for field in RefugeAmenities.AMENITY_FIELDS}


def _changed_flags(info_comp: dict, seen: dict) -> dict:
    return {field: value for field, value in _amenity_flags(info_comp).items() if value != bool(seen.get(field))}


def _merge_links(proposed: list, seen: list, current: list) -> list:
    kept = [url for url in proposed if url not in seen or url in current]
    added = [url for url in current if url not in seen and url not in kept]
    if len(kept) + len(added) > MAX_LINKS:
        logger.warning('Enllaços que no caben al refugi en aprovar una proposta: %d', len(kept) + len(added) - MAX_LINKS)
    return (kept + added)[:MAX_LINKS]


def _replace_links(refuge_id, urls: list) -> None:
    RefugeLink.objects.filter(refuge_id=refuge_id).delete()
    if not urls:
        return
    try:
        with transaction.atomic():
            RefugeLink.objects.bulk_create(
                [RefugeLink(url=url, refuge_id=refuge_id, position=i) for i, url in enumerate(urls)])
    except IntegrityError as exc:
        if constraint_name(exc) == 'refuge_links_pkey':
            raise LinkAlreadyUsed('A link of the proposal already belongs to another refuge') from exc
        raise


def _apply_create(proposal: RefugeProposal):
    payload = proposal.payload
    columns = _refuge_columns(payload)
    columns.setdefault('description', '')
    columns['modified_at'] = _madrid_date(proposal.created_at)
    refuge = Refuge.objects.create(**columns)
    RefugeAmenities.objects.create(refuge=refuge, **_amenity_flags(payload.get('info_comp') or {}))
    _replace_links(refuge.pk, payload.get('links') or [])
    return refuge.pk


def _apply_update(proposal: RefugeProposal) -> None:
    payload, seen = proposal.payload, proposal.refuge_snapshot or {}
    columns = _refuge_columns(payload)
    columns['modified_at'] = _madrid_date(proposal.created_at)
    if not Refuge.objects.filter(pk=proposal.refuge_id).update(**columns):
        raise RefugeNotFound('Refuge does not exists')
    if 'info_comp' in payload:
        flags = _changed_flags(payload['info_comp'] or {}, seen.get('info_comp') or {})
        if flags and not RefugeAmenities.objects.filter(refuge_id=proposal.refuge_id).update(**flags):
            RefugeAmenities.objects.create(refuge_id=proposal.refuge_id, **flags)
    if 'links' in payload:
        current = list(RefugeLink.objects.filter(refuge_id=proposal.refuge_id).order_by('position')
                       .values_list('url', flat=True))
        _replace_links(proposal.refuge_id, _merge_links(payload['links'] or [], seen.get('links') or [], current))


def _delete_files(service, keys: list, what: str) -> list:
    try:
        return list(service.delete_files(keys).get('failed') or [])
    except Exception as exc:
        raise MediaStorageError(f'R2 ha fallat en esborrar {what}') from exc


def _own_keys(refuge_id, keys: list) -> list:
    prefix = f'refugis-lliures/{refuge_id}/'
    own = [key for key in keys if key.startswith(prefix) and '..' not in key]
    if len(own) != len(keys):
        logger.warning("Claus d'R2 fora del prefix del refugi %s ignorades: %d", refuge_id, len(keys) - len(own))
    return own


def _apply_delete(proposal: RefugeProposal, reviewer_uid: str, media_service=None):
    refuge_id = proposal.refuge_id

    def reject_pending():
        pending = RefugeProposal.objects.filter(refuge_id=refuge_id, status=Status.PENDING).exclude(pk=proposal.pk)
        rejected = list(pending.select_for_update().order_by('pk'))
        pending.update(
            status=Status.REJECTED, reviewed_at=TransactionNow(), rejection_reason=DELETED_REASON, reviewer=None)
        for other in rejected:
            _notify_review(Event.PROPOSAL_REJECTED, other, reviewer_uid)

    reject_pending()
    # `FOR UPDATE` espera els `INSERT` en vol (la seva FK té `KEY SHARE` del refugi) i atura els nous: un cop agafat, ja
    # es veuen totes les propostes i els mitjans que hi pengen.
    if not Refuge.objects.select_for_update().filter(pk=refuge_id).exists():
        raise RefugeNotFound('Refuge does not exists')
    reject_pending()
    with system_context():
        rows = list(RefugeMedia.objects.filter(refuge_id=refuge_id).values_list('key', 'thumb_key'))
    Refuge.objects.filter(pk=refuge_id).delete()
    keys = _own_keys(refuge_id, [key for key, _ in rows])
    thumbs = _own_keys(refuge_id, [thumb for _, thumb in rows if thumb])
    if keys:
        service = media_service or r2_media_service.get_refugi_media_service()
        if _delete_files(service, keys, 'els fitxers del refugi'):
            raise MediaStorageError('R2 no ha esborrat tots els fitxers del refugi')
    return thumbs


def approve_proposal(*, proposal_id, reviewer_uid: str, media_service=None) -> None:
    thumbs = []
    with transaction.atomic():
        proposal = _lock_pending(proposal_id)
        refuge_id = proposal.refuge_id
        if proposal.action == Action.CREATE:
            refuge_id = _apply_create(proposal)
        elif proposal.action == Action.UPDATE:
            _apply_update(proposal)
        updated = RefugeProposal.objects.filter(pk=proposal.pk, status=Status.PENDING).update(
            status=Status.APPROVED, reviewer_id=reviewer_uid, reviewed_at=TransactionNow(), refuge_id=refuge_id)
        if updated != 1:
            raise ProposalAlreadyReviewed(Status.APPROVED)
        if proposal.action == Action.DELETE:
            thumbs = _apply_delete(proposal, reviewer_uid, media_service)
        _notify_review(Event.PROPOSAL_APPROVED, proposal, reviewer_uid)
    if thumbs:
        service = media_service or r2_media_service.get_refugi_media_service()
        try:
            failed = _delete_files(service, thumbs, 'les miniatures del refugi')
        except MediaStorageError:
            failed = thumbs
        if failed:
            logger.warning('Miniatures òrfenes a R2: %d fitxers', len(failed))


def reject_proposal(*, proposal_id, reviewer_uid: str, reason: Optional[str] = None) -> None:
    with transaction.atomic():
        proposal = _lock_pending(proposal_id)
        RefugeProposal.objects.filter(pk=proposal.pk, status=Status.PENDING).update(
            status=Status.REJECTED, reviewer_id=reviewer_uid, reviewed_at=TransactionNow(),
            rejection_reason=reason or None)
        _notify_review(Event.PROPOSAL_REJECTED, proposal, reviewer_uid)
