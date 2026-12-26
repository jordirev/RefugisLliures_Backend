# Guia — Gestionar administradors i usar els endpoints admin

> **[FET]** comprovat al codi · **[INFERÈNCIA]** deducció · **[NO VERIFICAT]** depèn de config externa.
> Context: [integrations/firebase-auth.md §Custom claims](../integrations/firebase-auth.md#custom-claims) · [flux 11 (health)](../flows/11-admin-cache-health.md) · [flux 5 (revisió de propostes)](../flows/05-refuge-proposals.md).

## Com es decideix qui és admin
Un usuari és admin si el seu ID token porta el **custom claim `role == 'admin'`** (`apps/core/rls_hook.py: is_admin_claims`). El permís `IsFirebaseAdmin` llegeix `request.user_claims`, que el middleware omple amb el token decodificat.

Un admin **bloquejat** per moderació (`users.users.is_blocked`) conserva el claim però no pot actuar com a admin: els endpoints d'admin li responen 403 `user_blocked` i a la resta és un usuari corrent (no esborra contingut d'altres ni veu els visitants d'un refugi o l'enllaç del grup d'una reforma aliena) **[FET]**. El bloqueig té efecte a la petició següent; per tornar-li l'accés, `unblock_user` (§6).

> ⚠️ Les docs antigues parlaven de `admin: true` o de la variable `FIREBASE_ADMIN_UIDS`: **tots dos són obsolets**. La llista d'UIDs a `.env` es va substituir per custom claims (nov. 2025) i `FIREBASE_ADMIN_UIDS` ja no es llegeix enlloc.

Endpoints que el requereixen: `GET /api/refuges-proposals/`, `POST /api/refuges-proposals/{id}/approve|reject/` (vegeu [ARCHITECTURE §4](../ARCHITECTURE.md)). L'esborrat d'un mitjà de refugi també deixa passar admins (comprovació de propietat a `apps/refuges/services.py: delete_media`).

## 1. Obtenir l'UID de l'usuari
- Firebase Console → **Authentication** → cerca l'usuari → copia l'UID.
- Des del client: `auth.currentUser.uid`.

## 2. Afegir / treure / consultar admins (`scripts/manage_admins.py`)
Requereix `FIREBASE_SERVICE_ACCOUNT_KEY` a `env/.env.development` (el script fa `django.setup()`, que inicialitza Firebase); amb `PRODUCTION=true` davant usa el de `env/.env.production` — vegeu [firebase-credentials.md](firebase-credentials.md).
```bash
python scripts/manage_admins.py add <uid>      # posa role='admin' (conserva la resta de claims), crea la fila de users + perfil a PostgreSQL i tanca les sessions
python scripts/manage_admins.py remove <uid>   # elimina el claim 'role' i tanca les sessions: perd l'accés a l'instant
python scripts/manage_admins.py check <uid>    # mostra email, si és admin i tots els claims
python scripts/manage_admins.py list           # taula de tots els usuaris amb el rol
```
**Perfil a PostgreSQL (chunk 3).** Tot endpoint autenticat exigeix fila a `users.users` (`HasProfile`, 403 `profile_required`), i això també val per als admins (inclosos `/api/refuges-proposals/` i `/api/admin/media-reports/`; no `/api/cache/*`). Per això `add` també crea la fila d'usuari + perfil públic amb `services.ensure_user` dins `system_context()` (`INSERT … ON CONFLICT DO NOTHING`: no trepitja un perfil existent; idempotent). Requereix `DATABASE_URL_APP` (rol `app`) a l'entorn del script; si falla el pas de PostgreSQL, el claim ja s'ha posat: torna a executar `add`. `remove` **no** esborra la fila d'usuari. L'admin pot, alternativament, fer `POST /api/users/` des de l'app.

Alternativa puntual (`python manage.py shell`; **no** crea el perfil):
```python
from firebase_admin import auth
auth.set_custom_user_claims('<uid>', {'role': 'admin'})   # ⚠️ sobreescriu els altres claims
print(auth.get_user('<uid>').custom_claims)
```

## 3. Tornar a iniciar sessió (obligatori)
`add` i `remove` tanquen les sessions de l'usuari (`revoke_refresh_tokens`): ha de fer logout + login. Els claims només arriben al backend amb un **token nou**; amb l'antic, un admin acabat d'afegir continua rebent 403 fins que caduca (≈1 h).

Si el claim s'ha posat amb l'alternativa puntual de dalt, que no tanca les sessions, n'hi ha prou de refrescar el token:
```javascript
await auth.currentUser.getIdToken(true);   // JS
```
```dart
await FirebaseAuth.instance.currentUser?.getIdToken(true);   // Flutter
```

## 4. Provar un endpoint d'admin
Els endpoints de cache (`/api/cache/*`) han desaparegut al chunk 11 (D43). Exemple amb un endpoint d'admin vigent:
```bash
curl -H "Authorization: Bearer <token_admin>" http://localhost:8000/api/refuges-proposals/
```
A Swagger (`/swagger/`): botó **Authorize** → `Bearer <token>` → *Authorize* → prova l'endpoint.

## 5. Tests unitaris
Mocka els claims a la request:
```python
request.user_claims = {'role': 'admin', 'uid': 'test-admin-uid'}
request.user_uid = 'test-admin-uid'
```
(patró de les vistes d'admin de `apps/proposals/tests/`).

## 6. Desbloquejar un usuari
Cap endpoint desbloqueja un compte (`users.users.is_blocked`): ni tan sols descartar la denúncia automàtica d'un fals positiu de la llista de hashes. Es fa amb una comanda (rol `app`, BD `default`):
```bash
python manage.py unblock_user <uid>                   # neteja el bloqueig i conserva els strikes
python manage.py unblock_user <uid> --reset-strikes   # també posa els strikes a 0
python manage.py unblock_user --list                  # bloquejos automàtics per abús vigents, i fins quan
```

Treu també el bloqueig automàtic per ús abusiu ([flux 14](../flows/14-rate-limiting.md#bloqueig-automàtic-fet)). Per a això cal el mateix `SECRET_KEY` i les mateixes `UPSTASH_*` que l'API; ella ho veu en un minut com a màxim **[FET]**.
Sense `--reset-strikes`, un usuari amb 3 strikes o més torna a quedar bloquejat amb el pròxim. No crea cap avís ni resol cap denúncia; queda a l'auditoria (`moderation.user_unblocked`). Un UID desconegut és un `CommandError`.

## Errors habituals
| Símptoma | Causa / solució |
|---|---|
| 403 just després de fer admin un usuari | Token antic: logout + login (pas 3) |
| 403 `profile_required` a un endpoint d'admin | L'admin no té fila a `users.users`: torna a executar `manage_admins.py add <uid>` o `POST /api/users/` |
| 403 `user_blocked` a un endpoint d'admin | El compte està bloquejat per moderació (§6) |
| 403 amb token refrescat | `check <uid>`: el claim ha de ser exactament `role: "admin"` |
| 401 `Token revocat` | S'ha executat `add`/`remove` o el compte està deshabilitat: logout + login (pas 3) |
| 401 `Error verificant el token` amb un token d'admin | L'API no ha pogut comprovar la revocació a Firebase: torna-ho a provar |
| 401 | Token absent, mal format o caducat ([flux 0](../flows/00-auth-request-pipeline.md)) |

## Seguretat i bones pràctiques
- Els claims viatgen dins el JWT: el client els pot **llegir** (no modificar). Límit de 1000 bytes.
- Mantén el nombre d'admins al mínim i revisa'l periòdicament (`list`).
- Retirar un admin és immediat amb `remove`. **Treure només el claim** (Firebase Console, `shell`) no ho és: el token vigent el manté fins que caduca (≈1 h). Si `remove` avisa que no ha pogut tancar les sessions, torna'l a executar. Deshabilitar el compte o revocar-ne les sessions també el fa fora a l'instant **[FET]**.
- Ampliacions possibles (no implementades): més rols (`moderator`), auditoria de canvis de rol, Cloud Function per gestionar rols des d'un super-admin.
