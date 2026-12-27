from rest_framework import serializers

from apps.refuges.serializers import RefugeIdField


class AnswerSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    creator_uid = serializers.CharField(source='creator_id')
    message = serializers.CharField()
    created_at = serializers.DateTimeField()
    parent_answer_id = serializers.UUIDField(allow_null=True)


class DoubtSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    refuge_id = serializers.UUIDField()
    creator_uid = serializers.CharField(source='creator_id')
    message = serializers.CharField()
    created_at = serializers.DateTimeField()
    answers_count = serializers.IntegerField()
    answers = serializers.SerializerMethodField()

    def get_answers(self, doubt):
        if not doubt.answers_count:
            return []
        return AnswerSerializer(doubt.answers.all(), many=True).data


class CreateDoubtSerializer(serializers.Serializer):
    refuge_id = RefugeIdField(max_length=100)
    message = serializers.CharField(max_length=2000)


class CreateAnswerSerializer(serializers.Serializer):
    message = serializers.CharField(max_length=2000)
