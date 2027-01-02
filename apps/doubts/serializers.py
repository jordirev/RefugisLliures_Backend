from rest_framework import serializers

from apps.core.timezone_utils import isoformat_madrid
from apps.refuges.serializers import RefugeIdField


def answer_to_dict(answer):
    return {
        'id': str(answer.pk),
        'creator_uid': answer.creator_id,
        'message': answer.message,
        'created_at': isoformat_madrid(answer.created_at),
        'parent_answer_id': str(answer.parent_answer_id) if answer.parent_answer_id else None,
    }


class AnswerSerializer(serializers.Serializer):
    def to_representation(self, instance):
        return answer_to_dict(instance)


class DoubtSerializer(serializers.Serializer):
    def to_representation(self, instance):
        return {
            'id': str(instance.pk),
            'refuge_id': str(instance.refuge_id),
            'creator_uid': instance.creator_id,
            'message': instance.message,
            'created_at': isoformat_madrid(instance.created_at),
            'answers_count': instance.answers_count,
            'answers': [answer_to_dict(a) for a in instance.answers.all()] if instance.answers_count else [],
        }


class CreateDoubtSerializer(serializers.Serializer):
    refuge_id = RefugeIdField(max_length=100)
    message = serializers.CharField(max_length=2000)


class CreateAnswerSerializer(serializers.Serializer):
    message = serializers.CharField(max_length=2000)
