from datetime import datetime, timezone
from typing import Any, Dict, List

from django.db.models import F, Q
from django.db.models.functions import Now
from firebase_admin import auth as firebase_auth

from apps.audit.models import AuditLog
from apps.core.rls import system_context
from apps.doubts.models import Answer, Doubt
from apps.experiences.models import Experience
from apps.moderation.models import MediaReport, ModerationNotice
from apps.notifications.models import NotificationMute, PushDevice
from apps.proposals.models import RefugeProposal
from apps.refuges.models import RefugeMedia
from apps.renovations.models import Renovation, RenovationExpelled, RenovationParticipant
from apps.uploads.models import UploadIntent
from apps.visits.models import VisitParticipant

from .models import FavouriteRefuge, UserAccount, UserAvatar, VisitedRefuge

MEDIA_FIELDS = ('key', 'thumb_key', 'content_type', 'width', 'height', 'size_bytes', 'uploaded_at')


def _instant(millis):
    return datetime.fromtimestamp(millis / 1000, timezone.utc) if millis else None


def _firebase_account(uid: str) -> Dict[str, Any]:
    record = firebase_auth.get_user(uid)
    return {
        'email': record.email,
        'email_verified': record.email_verified,
        'display_name': record.display_name,
        'phone_number': record.phone_number,
        'photo_url': record.photo_url,
        'providers': [{'provider': p.provider_id, 'email': p.email, 'display_name': p.display_name,
                       'photo_url': p.photo_url} for p in record.provider_data],
        'created_at': _instant(record.user_metadata.creation_timestamp),
        'last_sign_in_at': _instant(record.user_metadata.last_sign_in_timestamp),
    }


def _with_urls(rows, presign) -> List[Dict[str, Any]]:
    return [{**row, 'url': presign(row['key'])} for row in rows]


def export_user_data(uid: str, presign) -> Dict[str, Any]:
    """
    Còpia de les dades d'una persona (art. 15 i 20 RGPD). No hi surt qui l'ha denunciada (dades d'un tercer) ni els
    registres amb `legal_hold`: dir-ho podria frustrar una investigació.
    """
    def own(model, owner, *fields, order=None, **aliases):
        rows = model.objects.filter(**{owner: uid})
        return list(rows.order_by(*(order or ['created_at'])).values(*fields, **aliases))

    refuge = {'refuge_name': F('refuge__name')}
    renovation = {'refuge_name': F('renovation__refuge__name'), 'ini_date': F('renovation__ini_date'),
                  'fin_date': F('renovation__fin_date')}
    with system_context():
        account = UserAccount.objects.filter(pk=uid).values(
            'uid', 'language', 'created_at', 'age_confirmed_at', 'age_threshold', 'moderation_strikes', 'is_blocked',
            'blocked_reason', 'blocked_at', username=F('public_profile__username')).get()
        activity = {
            'favourite_refuges': own(FavouriteRefuge, 'user_id', 'refuge_id', 'created_at', **refuge),
            'visited_refuges': own(VisitedRefuge, 'user_id', 'refuge_id', 'visited_on', 'created_at', **refuge),
            'planned_visits': own(VisitParticipant, 'user_id', 'refuge_id', 'visit_date', 'num_visitors',
                                  'created_at', **refuge),
            'experiences': own(Experience, 'creator_id', 'id', 'refuge_id', 'comment', 'condition', 'visited_on',
                               'created_at', 'modified_at', **refuge),
            'doubts': own(Doubt, 'creator_id', 'id', 'refuge_id', 'message', 'created_at', **refuge),
            'answers': own(Answer, 'creator_id', 'id', 'doubt_id', 'parent_answer_id', 'message', 'created_at',
                           refuge_name=F('doubt__refuge__name')),
            'renovations_created': own(Renovation, 'creator_id', 'id', 'refuge_id', 'ini_date', 'fin_date',
                                       'description', 'materials_needed', 'created_at', 'finished_at',
                                       group_link=F('group_link_row__group_link'), **refuge),
            'renovations_joined': own(RenovationParticipant, 'user_id', 'renovation_id', 'created_at', **renovation),
            'renovations_expelled': own(RenovationExpelled, 'user_id', 'renovation_id', 'expelled_at',
                                        order=['expelled_at'], **renovation),
            'proposals': own(RefugeProposal, 'creator_id', 'id', 'refuge_id', 'action', 'status', 'payload',
                             'comment', 'created_at', 'reviewed_at', 'rejection_reason', **refuge),
        }
        avatar = own(UserAvatar, 'user_id', *MEDIA_FIELDS, order=['uploaded_at'])
        media = own(RefugeMedia, 'creator_id', *MEDIA_FIELDS, 'refuge_id', 'experience_id', 'renovation_id', 'media_type',
                    'status', 'taken_at', 'rights_confirmed_at', 'external_source_url', order=['uploaded_at'], **refuge)
        uploads = own(UploadIntent, 'user_id', 'id', 'target', 'content_type', 'size', 'status', 'taken_at',
                      'rights_confirmed_at', 'created_at')
        moderation = {
            'reports_sent': own(MediaReport, 'reporter_id', 'id', 'refuge_id', 'content_type', 'media_key',
                                'content_id', 'reason', 'details', 'status', 'created_at', 'resolved_at', **refuge),
            'notices': own(ModerationNotice, 'user_id', 'id', 'type', 'statement', 'refuge_id', 'content_type',
                           'media_key', 'content_id', 'reason', 'action', 'automated', 'strikes', 'created_at', **refuge),
        }
        notifications = {
            'devices': own(PushDevice, 'user_id', 'token', 'seen_at', order=['seen_at']),
            'muted': [row['kind'] for row in own(NotificationMute, 'user_id', 'kind', order=['kind'])],
        }
        action_log = list(
            AuditLog.objects.filter(Q(actor_id=uid) | Q(subject_id=uid), legal_hold=False, expire_at__gt=Now())
            .order_by('created_at').values('action', 'target_type', 'target_id', 'created_at'))
    # Un admin també hi té entrades sobre contingut d'altri: només surt què va fer, no sobre què
    for entry in action_log:
        if entry['action'].startswith('moderation.'):
            entry['target_id'] = None
    return {
        'account': account,
        'sign_in': _firebase_account(uid),
        'activity': activity,
        'avatar': _with_urls(avatar, presign),
        'media': _with_urls(media, presign),
        'uploads_in_progress': uploads,
        'moderation': moderation,
        'notifications': notifications,
        'action_log': action_log,
    }
