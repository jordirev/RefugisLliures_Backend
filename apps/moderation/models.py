from django.db import models
from django.db.models import F, Q, Value
from django.db.models.lookups import Exact, GreaterThanOrEqual, LessThanOrEqual

from apps.accounts.models import UserAccount
from apps.core.db_functions import UUIDV7, TransactionNow, btrim, char_length
from apps.refuges.models import Refuge

from .fields import FixedCharField

REPORT_DETAILS_MAX_LENGTH = 1000
REPORT_STATEMENT_MAX_LENGTH = 2000

AUTO_HIDE_DISTINCT_REPORTERS = 3


class ReportReason(models.TextChoices):
    CHILD_SEXUAL_ABUSE = 'child_sexual_abuse'
    CHILD_ENDANGERMENT = 'child_endangerment'
    SEXUAL_NONCONSENSUAL = 'sexual_nonconsensual'
    VIOLENCE_GORE = 'violence_gore'
    TERRORISM_EXTREMISM = 'terrorism_extremism'
    HATE_SPEECH = 'hate_speech'
    HARASSMENT_BULLYING = 'harassment_bullying'
    ANIMAL_CRUELTY = 'animal_cruelty'
    SELF_HARM = 'self_harm'
    ILLEGAL_GOODS = 'illegal_goods'
    MY_IMAGE = 'my_image'
    PRIVACY_PERSONAL_DATA = 'privacy_personal_data'
    INTELLECTUAL_PROPERTY = 'intellectual_property'
    FRAUD_SCAM_SPAM = 'fraud_scam_spam'
    MISLEADING_IRRELEVANT = 'misleading_irrelevant'
    OTHER = 'other'


AUTO_HIDE_REASONS = frozenset({
    ReportReason.CHILD_SEXUAL_ABUSE.value, ReportReason.CHILD_ENDANGERMENT.value,
    ReportReason.SEXUAL_NONCONSENSUAL.value, ReportReason.TERRORISM_EXTREMISM.value, ReportReason.MY_IMAGE.value})
CSAM_REASON = ReportReason.CHILD_SEXUAL_ABUSE.value


class ContentType(models.TextChoices):
    MEDIA = 'media'
    EXPERIENCE = 'experience'
    DOUBT = 'doubt'
    ANSWER = 'answer'


TEXT_TYPES = (ContentType.EXPERIENCE.value, ContentType.DOUBT.value, ContentType.ANSWER.value)


class ReportStatus(models.TextChoices):
    PENDING = 'pending'
    RESOLVED = 'resolved'


class ReportPriority(models.TextChoices):
    HIGH = 'high'
    NORMAL = 'normal'


class ReportAction(models.TextChoices):
    DISMISS = 'dismiss'
    REMOVE = 'remove'
    REMOVE_AND_STRIKE = 'remove_and_strike'


class ReportSource(models.TextChoices):
    USER = 'user'
    AUTOMATIC = 'automatic'


class NoticeType(models.TextChoices):
    CONTENT_HIDDEN = 'content_hidden'
    CONTENT_RESTORED = 'content_restored'
    CONTENT_REMOVED = 'content_removed'
    STRIKE = 'strike'
    ACCOUNT_BLOCKED = 'account_blocked'
    UPLOAD_BLOCKED = 'upload_blocked'


class NoticeAction(models.TextChoices):
    DISMISS = 'dismiss'
    REMOVE = 'remove'
    REMOVE_AND_STRIKE = 'remove_and_strike'
    AUTO_HIDE = 'auto_hide'
    UPLOAD_BLOCKED = 'upload_blocked'


class HashCategory(models.TextChoices):
    CSAM = 'csam'
    OTHER = 'other'


class MediaReport(models.Model):
    id = models.UUIDField(primary_key=True, db_default=UUIDV7, editable=False)
    refuge = models.ForeignKey(
        Refuge, null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False,
        db_column='refuge_id', related_name='+')
    content_type = models.CharField(max_length=10, choices=ContentType.choices, db_default=ContentType.MEDIA)
    media_key = models.CharField(max_length=500, null=True, blank=True)
    content_id = models.UUIDField(null=True, blank=True)
    content_text = models.TextField(null=True, blank=True)
    removed_text = models.TextField(null=True, blank=True)
    reporter = models.ForeignKey(
        UserAccount, null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False,
        db_column='reporter_uid', related_name='+')
    reason = models.CharField(max_length=32, choices=ReportReason.choices)
    details = models.TextField(null=True, blank=True)
    media_creator = models.ForeignKey(
        UserAccount, null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False,
        db_column='media_creator_uid', related_name='+')
    status = models.CharField(max_length=8, choices=ReportStatus.choices, db_default=ReportStatus.PENDING)
    priority = models.CharField(max_length=6, choices=ReportPriority.choices, db_default=ReportPriority.NORMAL)
    created_at = models.DateTimeField(db_default=TransactionNow())
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        UserAccount, null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False,
        db_column='resolved_by', related_name='+')
    action = models.CharField(max_length=20, null=True, blank=True, choices=ReportAction.choices)
    statement = models.TextField(null=True, blank=True)
    source = models.CharField(max_length=9, choices=ReportSource.choices, db_default=ReportSource.USER)
    legal_hold = models.BooleanField(db_default=False)
    anonymized_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'moderation"."media_reports'
        constraints = [
            models.CheckConstraint(condition=Q(reason__in=ReportReason.values), name='media_reports_reason_ck'),
            models.CheckConstraint(
                condition=Q(content_type=ContentType.MEDIA, media_key__isnull=False, content_id__isnull=True,
                            content_text__isnull=True, removed_text__isnull=True)
                | Q(content_type__in=TEXT_TYPES, media_key__isnull=True, content_id__isnull=False,
                    content_text__isnull=False),
                name='media_reports_content_ck'),
            models.CheckConstraint(condition=Q(status__in=ReportStatus.values), name='media_reports_status_ck'),
            models.CheckConstraint(condition=Q(priority__in=ReportPriority.values), name='media_reports_priority_ck'),
            models.CheckConstraint(condition=Q(action__isnull=True) | Q(action__in=ReportAction.values),
                                   name='media_reports_action_ck'),
            models.CheckConstraint(condition=Q(source__in=ReportSource.values), name='media_reports_source_values_ck'),
            models.CheckConstraint(
                condition=~Q(reason=ReportReason.OTHER)
                | (Q(details__isnull=False) & ~Exact(btrim('details'), Value(''))),
                name='media_reports_other_details_ck'),
            models.CheckConstraint(
                condition=Q(details__isnull=True)
                | LessThanOrEqual(char_length('details'), Value(REPORT_DETAILS_MAX_LENGTH)),
                name='media_reports_details_len_ck'),
            models.CheckConstraint(
                condition=Q(statement__isnull=True)
                | LessThanOrEqual(char_length('statement'), Value(REPORT_STATEMENT_MAX_LENGTH)),
                name='media_reports_statement_len_ck'),
            models.CheckConstraint(
                condition=(Q(source=ReportSource.USER) & (Q(reporter__isnull=False) | Q(anonymized_at__isnull=False)))
                | (Q(source=ReportSource.AUTOMATIC) & Q(reporter__isnull=True)),
                name='media_reports_source_ck'),
            models.CheckConstraint(condition=Q(anonymized_at__isnull=True) | Q(legal_hold=True),
                                   name='media_reports_hold_ck'),
            models.CheckConstraint(
                condition=(Q(status=ReportStatus.PENDING) & Q(resolved_at__isnull=True) & Q(resolved_by__isnull=True)
                           & Q(action__isnull=True) & Q(statement__isnull=True))
                | (Q(status=ReportStatus.RESOLVED) & Q(resolved_at__isnull=False) & Q(action__isnull=False)
                   & Q(statement__isnull=False)),
                name='media_reports_resolution_ck'),
            models.CheckConstraint(
                condition=Q(reporter__isnull=True) | Q(media_creator__isnull=True) | ~Q(reporter=F('media_creator')),
                name='media_reports_not_own_ck'),
            models.UniqueConstraint(fields=['refuge', 'media_key', 'reporter'], condition=Q(reporter__isnull=False),
                                    name='media_reports_unique_reporter_uq'),
            models.UniqueConstraint(fields=['content_type', 'content_id', 'reporter'],
                                    condition=Q(content_id__isnull=False, reporter__isnull=False,
                                                status=ReportStatus.PENDING),
                                    name='media_reports_unique_text_uq'),
            models.UniqueConstraint(
                fields=['refuge', 'media_key'], condition=Q(source=ReportSource.AUTOMATIC, status=ReportStatus.PENDING),
                nulls_distinct=False, name='media_reports_unique_auto_uq'),
        ]
        indexes = [
            models.Index(fields=['status', 'priority', 'created_at', 'id'], name='media_reports_list_idx'),
            models.Index(fields=['reporter'], name='media_reports_reporter_idx'),
            models.Index(fields=['media_creator'], name='media_reports_creator_idx',
                         condition=Q(media_creator__isnull=False)),
            models.Index(fields=['resolved_by'], name='media_reports_resolver_idx',
                         condition=Q(resolved_by__isnull=False)),
        ]

    def __str__(self):
        return f'MediaReport {self.pk}'


class ModerationNotice(models.Model):
    id = models.UUIDField(primary_key=True, db_default=UUIDV7, editable=False)
    user = models.ForeignKey(
        UserAccount, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False, db_column='user_uid',
        related_name='+')
    type = models.CharField(max_length=20, choices=NoticeType.choices)
    statement = models.TextField()
    created_at = models.DateTimeField(db_default=TransactionNow())
    refuge = models.ForeignKey(
        Refuge, null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False,
        db_column='refuge_id', related_name='+')
    content_type = models.CharField(max_length=10, choices=ContentType.choices, db_default=ContentType.MEDIA)
    media_key = models.CharField(max_length=500, null=True, blank=True)
    content_id = models.UUIDField(null=True, blank=True)
    reason = models.CharField(max_length=32, null=True, blank=True, choices=ReportReason.choices)
    action = models.CharField(max_length=20, null=True, blank=True, choices=NoticeAction.choices)
    report = models.ForeignKey(
        MediaReport, null=True, blank=True, on_delete=models.DO_NOTHING, db_constraint=False, db_index=False,
        db_column='report_id', related_name='+')
    automated = models.BooleanField(db_default=False)
    strikes = models.SmallIntegerField(null=True, blank=True)

    class Meta:
        db_table = 'moderation"."moderation_notices'
        constraints = [
            models.CheckConstraint(condition=Q(type__in=NoticeType.values), name='moderation_notices_type_ck'),
            models.CheckConstraint(
                condition=Q(content_type=ContentType.MEDIA, content_id__isnull=True)
                | Q(content_type__in=TEXT_TYPES, media_key__isnull=True, content_id__isnull=False),
                name='moderation_notices_content_ck'),
            models.CheckConstraint(condition=Q(action__isnull=True) | Q(action__in=NoticeAction.values),
                                   name='moderation_notices_action_ck'),
            models.CheckConstraint(condition=Q(reason__isnull=True) | Q(reason__in=ReportReason.values),
                                   name='moderation_notices_reason_ck'),
            models.CheckConstraint(condition=Q(strikes__isnull=True) | GreaterThanOrEqual(F('strikes'), Value(0)),
                                   name='moderation_notices_strikes_ck'),
        ]
        indexes = [
            models.Index(fields=['user', '-created_at', '-id'], name='moderation_notices_user_idx'),
            models.Index(fields=['report'], name='moderation_notices_report_idx', condition=Q(report__isnull=False)),
            models.Index(fields=['refuge'], name='moderation_notices_refuge_idx', condition=Q(refuge__isnull=False)),
        ]

    def __str__(self):
        return f'ModerationNotice {self.pk}'


class HashBlocklistEntry(models.Model):
    id = models.UUIDField(primary_key=True, db_default=UUIDV7, editable=False)
    sha256 = FixedCharField(max_length=64, null=True, blank=True)
    phash = models.BigIntegerField(null=True, blank=True)
    category = models.CharField(max_length=16, choices=HashCategory.choices, db_default=HashCategory.CSAM)
    source = models.CharField(max_length=100)
    added_at = models.DateTimeField(db_default=TransactionNow())

    class Meta:
        db_table = 'moderation"."moderation_hash_blocklist'
        constraints = [
            models.CheckConstraint(condition=Q(sha256__isnull=True) | Q(sha256__regex=r'^[0-9a-f]{64}$'),
                                   name='moderation_hash_blocklist_sha256_ck'),
            models.CheckConstraint(condition=Q(category__in=HashCategory.values),
                                   name='moderation_hash_blocklist_category_ck'),
            models.CheckConstraint(condition=Q(sha256__isnull=False) | Q(phash__isnull=False),
                                   name='moderation_hash_blocklist_any_ck'),
            models.UniqueConstraint(fields=['sha256'], condition=Q(sha256__isnull=False),
                                    name='moderation_hash_blocklist_sha256_uq'),
        ]

    def __str__(self):
        return f'HashBlocklistEntry {self.pk}'
