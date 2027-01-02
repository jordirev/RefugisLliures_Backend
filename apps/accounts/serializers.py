from datetime import datetime

from rest_framework import serializers

from apps.uploads.serializers import MediaItemSerializer
from apps.core.rate_limit import MAX_USERS_PER_REQUEST
from apps.core.serializers import PastDateField
from apps.core.timezone_utils import get_madrid_today, isoformat_madrid
from apps.refuges.serializers import CoordinatesSerializer, media_to_dict

from .models import Language, UserAccount

USERNAME_HELP = "Nom d'usuari (buit o de 2 a 255 caràcters)"
LANGUAGE_HELP = "Idioma preferit: un codi del catàleg `users.languages` (ca, es, en, fr, eu, gl, oc, pt)"
BIRTH_DATE_HELP = ("Data de naixement (YYYY-MM-DD). Només s'usa per comprovar l'edat mínima (16); no es desa.")


def validate_birth_date_value(value):
    if value > get_madrid_today():
        raise serializers.ValidationError('La data de naixement no pot ser futura')
    if value.year < 1900:
        raise serializers.ValidationError('Data de naixement no vàlida')
    return value


class _UsernameLanguageMixin:
    def validate_username(self, value):
        value = (value or '').strip()
        if value and len(value) < 2:
            raise serializers.ValidationError("El nom d'usuari ha de tenir almenys 2 caràcters")
        return value

    def validate_language(self, value):
        value = value.strip().lower()
        if not Language.objects.filter(code=value).exists():
            codes = ', '.join(Language.objects.order_by('code').values_list('code', flat=True))
            raise serializers.ValidationError(f'Idioma no vàlid. Opcions vàlides: {codes}')
        return value


class UserCreateSerializer(_UsernameLanguageMixin, serializers.Serializer):
    username = serializers.CharField(max_length=255, allow_blank=True, required=False, help_text=USERNAME_HELP)
    language = serializers.CharField(max_length=8, required=False, help_text=LANGUAGE_HELP)
    birth_date = serializers.DateField(required=False, input_formats=['%Y-%m-%d'], help_text=BIRTH_DATE_HELP)

    def validate_birth_date(self, value):
        return validate_birth_date_value(value)


class UserUpdateSerializer(_UsernameLanguageMixin, serializers.Serializer):
    username = serializers.CharField(max_length=255, allow_blank=True, required=False, help_text=USERNAME_HELP)
    language = serializers.CharField(max_length=8, required=False, help_text=LANGUAGE_HELP)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError('Almenys un camp ha de ser proporcionat per actualitzar')
        return attrs


class AgeConfirmationSerializer(serializers.Serializer):
    birth_date = serializers.DateField(required=True, input_formats=['%Y-%m-%d'], help_text=BIRTH_DATE_HELP)

    def validate_birth_date(self, value):
        return validate_birth_date_value(value)


class UserLookupSerializer(serializers.Serializer):
    uids = serializers.CharField(help_text=f"UIDs separats per comes, sense repetir-ne cap (màxim {MAX_USERS_PER_REQUEST})")

    def validate_uids(self, value):
        uids = value.split(',')
        if len(self.initial_data.getlist('uids')) > 1:
            raise serializers.ValidationError("El paràmetre `uids` només hi pot ser un cop")
        if len(uids) > MAX_USERS_PER_REQUEST:
            raise serializers.ValidationError(f'Com a màxim {MAX_USERS_PER_REQUEST} usuaris per petició')
        max_length = UserAccount._meta.pk.max_length
        if any(not uid or uid != uid.strip() or len(uid) > max_length for uid in uids):
            raise serializers.ValidationError('Hi ha un UID no vàlid')
        if len(set(uids)) != len(uids):
            raise serializers.ValidationError('Hi ha UIDs repetits')
        return uids


class RefugeIdSerializer(serializers.Serializer):
    refuge_id = serializers.CharField(max_length=255, help_text='Identificador del refugi (UUID)')


class VisitedRefugeSerializer(RefugeIdSerializer):
    visited_on = PastDateField(required=False, allow_null=True,
                               help_text='Dia de la visita (YYYY-MM-DD), no futur; es conserva el més recent')


def avatar_to_dict(data, uid, presign):
    if not data:
        return None
    if not isinstance(data, dict):
        data = {f: getattr(data, f) for f in ('key', 'thumb_key', 'width', 'height', 'blurhash', 'uploaded_at')}
    uploaded_at = data.get('uploaded_at')
    if isinstance(uploaded_at, str):
        uploaded_at = datetime.fromisoformat(uploaded_at)
    url = presign(data['key'])
    return {
        'key': data['key'],
        'url': url,
        'thumb_url': presign(data['thumb_key']) if data.get('thumb_key') else url,
        'media_type': 'image',
        'width': data.get('width'),
        'height': data.get('height'),
        'blurhash': data.get('blurhash'),
        'creator_uid': uid,
        'uploaded_at': isoformat_madrid(uploaded_at),
        'taken_at': None,
        'external_source_url': None,
        'experience_id': None,
        'renovation_id': None,
    }


def own_profile_to_dict(user, counts, presign):
    profile = user.public_profile
    return {
        'uid': user.uid,
        'username': profile.username,
        'avatar_metadata': avatar_to_dict(getattr(user, 'avatar_json', None), user.uid, presign),
        'language': user.language_id,
        'favourite_refuges': [str(i) for i in getattr(user, 'favourite_ids', [])],
        'visited_refuges': [str(i) for i in getattr(user, 'visited_ids', [])],
        'uploaded_photos_keys': list(getattr(user, 'photo_keys', [])),
        'num_shared_experiences': counts['num_shared_experiences'],
        'num_renovated_refuges': counts['num_renovated_refuges'],
        'created_at': isoformat_madrid(user.created_at),
        'age_confirmed': user.age_confirmed_at is not None,
    }


def public_profile_to_dict(profile, presign):
    return {
        'uid': profile.user_id,
        'username': profile.username,
        'avatar_metadata': avatar_to_dict(getattr(profile, 'avatar_json', None), profile.user_id, presign),
    }


def refuge_summary_to_dict(refuge, first_media, presign):
    return {
        'id': str(refuge.pk),
        'name': refuge.name,
        'type': refuge.type_id,
        'region': refuge.region,
        'places': refuge.places,
        'coord': {'lat': refuge.coord.y, 'long': refuge.coord.x},
        'images_metadata': [media_to_dict(first_media, presign)] if first_media is not None else None,
    }


class UserSerializer(serializers.Serializer):
    uid = serializers.CharField()
    username = serializers.CharField(allow_blank=True)
    avatar_metadata = MediaItemSerializer(allow_null=True)
    language = serializers.CharField()
    favourite_refuges = serializers.ListField(child=serializers.CharField())
    visited_refuges = serializers.ListField(child=serializers.CharField())
    uploaded_photos_keys = serializers.ListField(child=serializers.CharField())
    num_shared_experiences = serializers.IntegerField()
    num_renovated_refuges = serializers.IntegerField()
    created_at = serializers.CharField()
    age_confirmed = serializers.BooleanField()


class PublicUserSerializer(serializers.Serializer):
    uid = serializers.CharField()
    username = serializers.CharField(allow_blank=True)
    avatar_metadata = MediaItemSerializer(allow_null=True)


class PublicUserListSerializer(serializers.Serializer):
    results = PublicUserSerializer(many=True)


class UserRefugeInfoSerializer(serializers.Serializer):
    id = serializers.CharField()
    name = serializers.CharField()
    type = serializers.CharField()
    region = serializers.CharField(allow_null=True)
    places = serializers.IntegerField(allow_null=True)
    coord = CoordinatesSerializer()
    images_metadata = MediaItemSerializer(many=True, allow_null=True)


class UserRefugeListSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    results = UserRefugeInfoSerializer(many=True)


class VisitedRefugeInfoSerializer(UserRefugeInfoSerializer):
    visited_on = serializers.DateField(allow_null=True, help_text="Dia de l'última visita coneguda; null si no se sap")


class VisitedRefugeListSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    results = VisitedRefugeInfoSerializer(many=True)
