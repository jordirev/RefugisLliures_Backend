from rest_framework import serializers

from apps.core.serializers import PastDateField
from apps.core.timezone_utils import isoformat_madrid
from apps.refuges.serializers import RefugeIdField, media_to_dict
from apps.uploads.serializers import MediaItemSerializer

from .models import COMMENT_MAX_LENGTH, CONDITION_MAX, CONDITION_MIN

VISITED_ON_HELP = 'Dia de la visita (YYYY-MM-DD), no futur; null si no se sap'


class ExperienceCreateSerializer(serializers.Serializer):
    refuge_id = RefugeIdField(required=True, allow_blank=False, max_length=100)
    comment = serializers.CharField(required=True, allow_blank=False, max_length=COMMENT_MAX_LENGTH)
    condition = serializers.IntegerField(required=True, min_value=CONDITION_MIN, max_value=CONDITION_MAX)
    visited_on = PastDateField(required=False, allow_null=True, help_text=VISITED_ON_HELP)


class ExperienceUpdateSerializer(serializers.Serializer):
    comment = serializers.CharField(required=False, allow_blank=False, max_length=COMMENT_MAX_LENGTH)
    condition = serializers.IntegerField(required=False, min_value=CONDITION_MIN, max_value=CONDITION_MAX)
    visited_on = PastDateField(required=False, allow_null=True, help_text=VISITED_ON_HELP)


class ExperienceResponseSerializer(serializers.Serializer):
    id = serializers.CharField()
    refuge_id = serializers.CharField()
    creator_uid = serializers.CharField()
    modified_at = serializers.CharField(help_text='ISO 8601 amb el desplaçament de Madrid')
    comment = serializers.CharField()
    condition = serializers.IntegerField(min_value=CONDITION_MIN, max_value=CONDITION_MAX)
    visited_on = serializers.DateField(allow_null=True, help_text=VISITED_ON_HELP)
    images_metadata = MediaItemSerializer(many=True)


class ExperienceWrapperSerializer(serializers.Serializer):
    experience = ExperienceResponseSerializer()


class ExperienceListResponseSerializer(serializers.Serializer):
    experiences = ExperienceResponseSerializer(many=True)


def experience_to_dict(experience, media, presign):
    return {
        'id': str(experience.pk),
        'refuge_id': str(experience.refuge_id),
        'creator_uid': experience.creator_id,
        'modified_at': isoformat_madrid(experience.modified_at),
        'comment': experience.comment,
        'condition': experience.condition,
        'visited_on': isoformat_madrid(experience.visited_on),
        'images_metadata': [media_to_dict(m, presign) for m in media],
    }
