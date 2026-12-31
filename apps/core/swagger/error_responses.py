from drf_yasg import openapi


ERROR_SCHEMA_SIMPLE = openapi.Schema(
    type=openapi.TYPE_OBJECT,
    properties={
        'error': openapi.Schema(type=openapi.TYPE_STRING, description="Missatge d'error")
    },
    required=['error']
)

ERROR_SCHEMA_401 = openapi.Schema(
    type=openapi.TYPE_OBJECT,
    properties={
        'error': openapi.Schema(type=openapi.TYPE_STRING, description="Missatge d'error"),
        'message': openapi.Schema(type=openapi.TYPE_STRING, description="Detall del problema d'autenticació")
    },
    required=['error', 'message']
)

ERROR_SCHEMA_WITH_DETAILS = openapi.Schema(
    type=openapi.TYPE_OBJECT,
    properties={
        'error': openapi.Schema(type=openapi.TYPE_STRING, description="Missatge d'error general"),
        'details': openapi.Schema(
            type=openapi.TYPE_OBJECT,
            description="Detalls específics dels errors de validació per camp",
            additional_properties=openapi.Schema(
                type=openapi.TYPE_ARRAY,
                items=openapi.Schema(type=openapi.TYPE_STRING)
            )
        )
    },
    required=['error']
)

ERROR_SCHEMA_OVERLAP = openapi.Schema(
    type=openapi.TYPE_OBJECT,
    properties={
        'error': openapi.Schema(type=openapi.TYPE_STRING, description="Missatge d'error"),
        'overlapping_renovation': openapi.Schema(
            type=openapi.TYPE_OBJECT,
            description="Informació de la renovation que solapa",
            properties={
                'id': openapi.Schema(type=openapi.TYPE_STRING),
                'creator_uid': openapi.Schema(type=openapi.TYPE_STRING),
                'refuge_id': openapi.Schema(type=openapi.TYPE_STRING),
                'ini_date': openapi.Schema(type=openapi.TYPE_STRING, format='date'),
                'fin_date': openapi.Schema(type=openapi.TYPE_STRING, format='date'),
                'description': openapi.Schema(type=openapi.TYPE_STRING),
                'materials_needed': openapi.Schema(type=openapi.TYPE_STRING),
                'group_link': openapi.Schema(type=openapi.TYPE_STRING, format='uri'),
                'participants_uids': openapi.Schema(
                    type=openapi.TYPE_ARRAY,
                    items=openapi.Schema(type=openapi.TYPE_STRING)
                )
            }
        )
    },
    required=['error', 'overlapping_renovation']
)

ERROR_400_INVALID_DATA = openapi.Response(
    description="Dades invàlides",
    schema=ERROR_SCHEMA_WITH_DETAILS,
    examples={
        "application/json": {
            "error": "Dades invàlides",
            "details": {
                "language": ["Idioma no vàlid. Opcions vàlides: ca, es, en, eu, fr, gl, oc, pt"]
            }
        }
    }
)

ERROR_400_INVALID_PARAMS = openapi.Response(
    description="Paràmetres de consulta invàlids",
    schema=ERROR_SCHEMA_WITH_DETAILS,
    examples={
        "application/json": {
            "error": "Invalid query parameters",
            "details": {
                "altitude_min": ["altitude_min ha de ser un enter positiu"],
                "places_max": ["places_max ha de ser menor o igual que places_min"]
            }
        }
    }
)

ERROR_400_ALREADY_PARTICIPANT = openapi.Response(
    description="L'usuari ja és participant d'aquesta renovation",
    schema=ERROR_SCHEMA_SIMPLE,
    examples={
        "application/json": {
            "error": "L'usuari ja és participant d'aquesta renovation"
        }
    }
)

ERROR_400_CREATOR_CANNOT_JOIN = openapi.Response(
    description="El creador no pot unir-se com a participant",
    schema=ERROR_SCHEMA_SIMPLE,
    examples={
        "application/json": {
            "error": "El creador no pot unir-se a la seva pròpia renovation"
        }
    }
)

ERROR_403_EXPELLED = openapi.Response(
    description="Usuari expulsat - No pot tornar a unir-se",
    schema=ERROR_SCHEMA_SIMPLE,
    examples={
        "application/json": {
            "error": "Aquest usuari ha estat expulsat d'aquesta renovation i no pot tornar a unir-se"
        }
    }
)

ERROR_401_UNAUTHORIZED = openapi.Response(
    description="No autenticat - Token d'autenticació invàlid o absent",
    schema=ERROR_SCHEMA_401,
    examples={
        "application/json": {
            "error": "No autenticat",
            "message": "Token d'autenticació no proporcionat"
        }
    }
)

ERROR_403_FORBIDDEN = openapi.Response(
    description="Permís denegat",
    schema=ERROR_SCHEMA_SIMPLE,
    examples={
        "application/json": {
            "error": "No tens permís per realitzar aquesta acció"
        }
    }
)

ERROR_403_NOT_CREATOR = openapi.Response(
    description="Només el creador pot realitzar aquesta acció",
    schema=ERROR_SCHEMA_SIMPLE,
    examples={
        "application/json": {
            "error": "Només el creador pot editar aquesta renovation"
        }
    }
)

ERROR_403_ADMIN_ONLY = openapi.Response(
    description="Només administradors",
    schema=ERROR_SCHEMA_SIMPLE,
    examples={
        "application/json": {
            "error": "Permís denegat - només administradors"
        }
    }
)

ERROR_404_USER_NOT_FOUND = openapi.Response(
    description="Usuari no trobat",
    schema=ERROR_SCHEMA_SIMPLE,
    examples={
        "application/json": {
            "error": "Usuari no trobat"
        }
    }
)

ERROR_404_REFUGI_NOT_FOUND = openapi.Response(
    description="Refugi no trobat",
    schema=ERROR_SCHEMA_SIMPLE,
    examples={
        "application/json": {
            "error": "Refugi not found"
        }
    }
)

ERROR_404_RENOVATION_NOT_FOUND = openapi.Response(
    description="Renovation no trobada",
    schema=ERROR_SCHEMA_SIMPLE,
    examples={
        "application/json": {
            "error": "Renovation no trobada"
        }
    }
)

ERROR_404_USER_OR_REFUGI = openapi.Response(
    description="Usuari o refugi no trobat",
    schema=ERROR_SCHEMA_SIMPLE,
    examples={
        "application/json": {
            "error": "Refugi no trobat"
        }
    }
)

ERROR_404_DOUBT_NOT_FOUND = openapi.Response(
    description="Dubte no trobat",
    schema=ERROR_SCHEMA_SIMPLE,
    examples={
        "application/json": {
            "error": "Dubte no trobat"
        }
    }
)

ERROR_404_ANSWER_NOT_FOUND = openapi.Response(
    description="Resposta no trobada",
    schema=ERROR_SCHEMA_SIMPLE,
    examples={
        "application/json": {
            "error": "Resposta no trobada"
        }
    }
)

ERROR_409_USER_EXISTS = openapi.Response(
    description="L'usuari ja existeix",
    schema=ERROR_SCHEMA_SIMPLE,
    examples={
        "application/json": {
            "error": "L'usuari ja existeix"
        }
    }
)

ERROR_409_RENOVATION_NOT_STARTED = openapi.Response(
    description='La reforma encara no ha començat',
    examples={
        "application/json": {
            "error": "renovation_not_started",
            "code": "renovation_not_started",
            "message": "La reforma encara no ha començat"
        }
    }
)

ERROR_409_OVERLAP = openapi.Response(
    description="Solapament temporal amb altra renovation",
    schema=ERROR_SCHEMA_OVERLAP,
    examples={
        "application/json": {
            "error": "Hi ha un solapament temporal amb una altra renovation del mateix refugi",
            "overlapping_renovation": {
                "id": "renovation_1",
                "creator_uid": "uid_abc123",
                "refuge_id": "refugi_colomers",
                "ini_date": "2025-12-15",
                "fin_date": "2025-12-20",
                "description": "Reparació del sostre i millora de l'aïllament",
                "materials_needed": "Teules, aïllant tèrmic, cargols",
                "group_link": "https://wa.me/group/abc123",
                "participants_uids": ["uid_def456", "uid_ghi789"]
            }
        }
    }
)

ERROR_500_INTERNAL_ERROR = openapi.Response(
    description="Error intern del servidor",
    schema=ERROR_SCHEMA_SIMPLE,
    examples={
        "application/json": {
            "error": "Error intern del servidor"
        }
    }
)

SUCCESS_204_NO_CONTENT = openapi.Response(
    description="Recurs eliminat correctament"
)

ERROR_404_MEDIA_NOT_FOUND = openapi.Response(
    description="Mitjà no trobat",
    schema=ERROR_SCHEMA_SIMPLE,
    examples={
        "application/json": {
            "error": "Mitjà no trobat"
        }
    }
)

ERROR_404_AVATAR_NOT_FOUND = openapi.Response(
    description="Avatar no trobat",
    schema=ERROR_SCHEMA_SIMPLE,
    examples={
        "application/json": {
            "error": "L'usuari no té cap avatar"
        }
    }
)

ERROR_403_NOT_MEDIA_OWNER = openapi.Response(
    description="No tens permís per eliminar aquest mitjà",
    schema=ERROR_SCHEMA_SIMPLE,
    examples={
        "application/json": {
            "error": "No tens permís per eliminar aquest mitjà"
        }
    }
)

ERROR_404_PROPOSAL_NOT_FOUND = openapi.Response(
    description='Proposta no trobada',
    schema=ERROR_SCHEMA_SIMPLE,
    examples={
        'application/json': {
            'error': 'Proposal not found',
            'code': 'proposal_not_found'
        }
    }
)

ERROR_409_PROPOSAL_ALREADY_CONFIRMED = openapi.Response(
    description="La proposta no està pendent que l'autor la revisi",
    schema=ERROR_SCHEMA_SIMPLE,
    examples={
        'application/json': {
            'error': 'proposal_already_confirmed',
            'code': 'proposal_already_confirmed'
        }
    }
)

ERROR_409_PROPOSAL_ALREADY_REVIEWED = openapi.Response(
    description='La proposta ja ha estat revisada',
    schema=ERROR_SCHEMA_SIMPLE,
    examples={
        'application/json': {
            'error': 'Proposal is already approved'
        }
    }
)


ERROR_SCHEMA_CODED = openapi.Schema(
    type=openapi.TYPE_OBJECT,
    properties={
        'error': openapi.Schema(type=openapi.TYPE_STRING, description="Codi d'error"),
        'code': openapi.Schema(type=openapi.TYPE_STRING, description="Codi d'error (mateix valor)"),
        'message': openapi.Schema(type=openapi.TYPE_STRING, description="Missatge llegible"),
    },
    required=['error', 'code']
)


def _coded(code, message):
    return {'error': code, 'code': code, 'message': message}


ERROR_403_UPLOAD_FORBIDDEN = openapi.Response(
    description="age_not_confirmed | user_blocked | not_owner",
    schema=ERROR_SCHEMA_CODED,
    examples={"application/json": _coded('user_blocked', "El teu compte està bloquejat per incompliment de les normes de la comunitat.")}
)

ERROR_403_REPORT_FORBIDDEN = openapi.Response(
    description="age_not_confirmed | user_blocked | own_media (l'autor no pot denunciar el seu mitjà)",
    schema=ERROR_SCHEMA_CODED,
    examples={"application/json": _coded('own_media', "No pots denunciar un contingut que has publicat tu")}
)

ERROR_403_TEXT_REPORT_FORBIDDEN = openapi.Response(
    description="age_not_confirmed | user_blocked | own_content (l'autor no pot denunciar el seu text)",
    schema=ERROR_SCHEMA_CODED,
    examples={"application/json": _coded('own_content', "No pots denunciar un contingut que has publicat tu")}
)

ERROR_404_TEXT_NOT_FOUND = openapi.Response(
    description="not_found: l'experiència, el dubte o la resposta no existeix",
    schema=ERROR_SCHEMA_CODED,
    examples={"application/json": _coded('not_found', "El contingut no existeix")}
)

ERROR_403_UNDERAGE = openapi.Response(
    description="L'usuari té menys de 16 anys",
    schema=ERROR_SCHEMA_CODED,
    examples={"application/json": _coded('underage', "Cal tenir 16 anys o més per utilitzar l'aplicació")}
)

ERROR_404_REPORT_NOT_FOUND = openapi.Response(
    description="Denúncia no trobada",
    schema=ERROR_SCHEMA_SIMPLE,
    examples={"application/json": {"error": "Report not found"}}
)

ERROR_409_ALREADY_REPORTED = openapi.Response(
    description="Ja has denunciat aquest contingut",
    schema=ERROR_SCHEMA_CODED,
    examples={"application/json": _coded('already_reported', "Ja has denunciat aquest contingut")}
)

ERROR_422_IDEMPOTENCY_KEY_REUSED = openapi.Response(
    description="La `Idempotency-Key` ja s'ha fet servir per a una petició amb una ruta o un cos diferents",
    schema=ERROR_SCHEMA_CODED,
    examples={"application/json": _coded('idempotency_key_reused',
                                         "Aquesta Idempotency-Key ja s'ha fet servir per a una altra petició")}
)

ERROR_409_TEXT_RESOLVE = openapi.Response(
    description="already_resolved | media_review_pending (abans cal resoldre la denúncia d'una foto de l'experiència)",
    schema=ERROR_SCHEMA_CODED,
    examples={"application/json": _coded('already_resolved', "La denúncia ja està resolta")}
)

ERROR_409_ALREADY_RESOLVED = openapi.Response(
    description="La denúncia ja està resolta",
    schema=ERROR_SCHEMA_CODED,
    examples={"application/json": _coded('already_resolved', "La denúncia ja està resolta")}
)
