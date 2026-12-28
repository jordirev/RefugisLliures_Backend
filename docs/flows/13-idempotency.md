# Flux 13 — Reenviar un POST sense crear duplicats (`Idempotency-Key`)

> **[FET]** comprovat al codi · **[INFERÈNCIA]** deducció · **[NO VERIFICAT]** depèn de config externa.

Si la connexió cau quan el servidor ja ha desat l'enviament però la resposta no arriba, l'app el torna a enviar. Amb la capçalera `Idempotency-Key`, el servidor reconeix el reenviament i torna la primera resposta en lloc de crear una altra fila **[FET]** (`apps/idempotency/`).

## Endpoints que la llegeixen [FET]
| Ruta (POST) | Vista |
|---|---|
| `/api/refuges-proposals/` | `ProposalCollectionAPIView` |
| `/api/refuges-proposals/{id}/confirm/` | `ProposalConfirmAPIView` |
| `/api/doubts/` | `DoubtListAPIView` |
| `/api/doubts/{doubt_id}/answers/` | `AnswerListAPIView` |
| `/api/doubts/{doubt_id}/answers/{answer_id}/` | `AnswerReplyAPIView` |
| `/api/experiences/` | `ExperienceListAPIView` |
| `/api/renovations/` | `RenovationListAPIView` |
| `/api/media/reports/` | `MediaReportsAPIView` |
| `/api/text-reports/` | `TextReportsAPIView` |

La resta la ignoren:
- `media/upload-intents/`: la resposta porta una URL PUT signada que podria haver caducat. Un intent repetit no publica res i caduca sol.
- Preferits i visitats: afegir, treure i tornar a afegir amb la mateixa clau tornaria la resposta vella sense afegir res.
- Visites, unir-se a una reforma, `upload-intents/confirm/`, aprovar i rebutjar propostes i `POST /users/`: ja no poden crear una segona fila.

## Contracte [FET]
| Cas | Resposta |
|---|---|
| Sense capçalera | Com sempre |
| Primera vegada | Com sempre; si és 2xx, es desa |
| Mateixa clau, ruta i cos | El mateix estat i cos que la primera vegada; no es crea res, ni es repeteixen auditoria, comptadors o avisos |
| Mateixa clau amb una ruta o un cos diferents | 422 `idempotency_key_reused` |
| Clau buida, amb espais, amb caràcters no ASCII o de més de 255 | 400 `idempotency_key_invalid` |
| La primera petició no va acabar en 2xx (4xx, 409 `possible_duplicates`, 5xx) | No es desa: es torna a provar |
| Dues peticions iguals alhora | La segona espera la primera i en torna la resposta. Si la primera falla, la segona crea. Si l'espera passa de 5 s (`lock_timeout`), 500: el client pot reintentar |

La clau és **per usuari**: dos usuaris poden enviar la mateixa. Del cos se'n compara el JSON interpretat (l'ordre de les claus i els espais no hi compten); `Accept-Language` no hi compta.

## Com funciona [FET]
`@idempotent` (`apps/idempotency/decorators.py`) embolcalla el `post`. DRF ja ha comprovat la sessió i els permisos abans d'entrar-hi: un usuari bloquejat rep 403 i no la resposta desada. Dins de la transacció de la petició:

1. `pg_advisory_xact_lock` de l'usuari i la clau, fins al `COMMIT`.
2. Es busca la clau a `users.idempotency_keys`. Si hi és i no ha caducat, es torna la resposta desada.
3. Si no hi és, s'executa la vista.
4. Si la resposta és 2xx, es desa **a la mateixa transacció** que la fila creada. Si no es pot desar, es desfà tot i surt un 500: sense la clau, el reintent crearia un duplicat.

## Dades i conservació [FET]
- `users.idempotency_keys` ([postgres-schema §2.25](../design/postgres-schema.md)): empremta SHA-256 de la ruta i el cos, estat i cos de la resposta. **Pot dur dades personals** (el text enviat, l'enllaç del grup d'una reforma).
- RLS: només la llegeix qui va fer l'enviament, ni tan sols un admin.
- S'esborra en cascada amb el compte.
- Caduca als 7 dies, el mateix que l'app conserva la clau. Una clau caducada ja no compta, i cada enviament nou amb clau esborra fins a 100 files caducades de qualsevol usuari. No hi ha cap procés programat: si ningú envia res, les files caducades es queden fins al pròxim enviament.
- Esborrar un dubte o una experiència no n'esborra la còpia de la resposta: caduca com les altres. Cancel·lar o eliminar una proposta sí (`_forget_submission`): si no, tornar a enviar la mateixa diria 201 sense crear res.

## Endpoint nou
Si un `POST` nou crea files i repetir-lo en crearia més, posa-hi `@idempotent` (entre `@swagger_auto_schema` i el `def`), `IDEMPOTENCY_KEY_PARAM` i el 422 a Swagger, una fila a la taula de dalt i una entrada a `ENDPOINTS` de `apps/idempotency/tests/integracio/test_idempotency_key.py`. No serveix per a una vista `non_atomic_requests`.
