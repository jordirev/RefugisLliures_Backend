from typing import List, Optional

from django.db.models import Prefetch

from apps.core.ids import parse_uuid

from .models import Answer, Doubt


def get_doubt(doubt_id) -> Optional[Doubt]:
    pk = parse_uuid(doubt_id)
    return None if pk is None else Doubt.objects.filter(pk=pk).first()


def get_answer(doubt_id, answer_id) -> Optional[Answer]:
    doubt_pk, answer_pk = parse_uuid(doubt_id), parse_uuid(answer_id)
    if doubt_pk is None or answer_pk is None:
        return None
    return Answer.objects.filter(pk=answer_pk, doubt_id=doubt_pk).first()


def list_doubts(refuge_id) -> List[Doubt]:
    pk = parse_uuid(refuge_id)
    if pk is None:
        return []
    answers = Prefetch('answers', queryset=Answer.objects.order_by('created_at', 'id'))
    doubts = list(Doubt.objects.filter(refuge_id=pk).order_by('-created_at', '-id').prefetch_related(answers))
    for doubt in doubts:
        doubt.answers_count = len(doubt.answers.all())
    return doubts
