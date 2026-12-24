# Guia — Cridar l'API amb un token de Firebase (client, cURL, Swagger)

> **[FET]** comprovat al codi · **[INFERÈNCIA]** deducció · **[NO VERIFICAT]** depèn de config externa.
> Com es verifica el token al backend: [flux 0](../flows/00-auth-request-pipeline.md). Quins endpoints són públics o privats: [ARCHITECTURE §4](../ARCHITECTURE.md).

## Resum
1. El client fa login amb **Firebase Auth** (el backend no crea comptes).
2. Obté l'**ID token** (JWT, caduca en ≈1 h).
3. L'envia a cada petició: `Authorization: Bearer <idToken>`.
4. El backend el verifica; si no és vàlid → 401. Si és vàlid però no té permís → 403.

Públics (sense token): `GET /api/health/`, `GET /api/refuges/`, `GET /api/refuges/{id}/`, `/swagger/`, `/swagger.json`, `/swagger.yaml`, `/redoc/`. Tota la resta requereix token (i alguns, a més, `IsSameUser` o admin).

> ⚠️ Un token **caducat o invàlid** a una ruta pública també dona 401: no s'ignora ([GOTCHAS #4](../GOTCHAS.md)).

## 1. Obtenir el token (JS / Firebase v9)
```javascript
import { getAuth, signInWithEmailAndPassword } from 'firebase/auth';
const auth = getAuth(app);
const cred = await signInWithEmailAndPassword(auth, email, password);
const token = await cred.user.getIdToken();          // getIdToken(true) força refresc
```

## 2. Fer peticions
```javascript
async function callAPI(path, options = {}) {
  const user = auth.currentUser;
  if (!user) throw new Error('No autenticat');
  const token = await user.getIdToken();              // el SDK el renova si cal
  const res = await fetch(`${API_URL}${path}`, {
    ...options,
    headers: { ...options.headers, Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
  });
  if (res.status === 401) throw new Error('Token invàlid o expirat');   // refrescar / login
  if (res.status === 403) {                                              // p. ex. uid d'un altre usuari
    const body = await res.clone().json().catch(() => ({}));
    if (body.error === 'profile_required') throw new Error('profile_required');   // cal fer POST /api/users/
    throw new Error('Permís denegat');
  }
  if (!res.ok) throw new Error(`Error ${res.status}`);
  return res.status === 204 ? null : res.json();
}

const me = await callAPI(`/api/users/${auth.currentUser.uid}/`);
```
**Perfil obligatori (chunk 3).** Un usuari acabat de registrar a Firebase Auth encara no té perfil al backend: tots els endpoints autenticats (tret de `POST /api/users/`) responen **403 `{"error": "profile_required"}`**. El client ha de cridar `POST /api/users/` (`{username?, language?, birth_date?}`) just després del registre o, si rep `profile_required`, fer-ho i reintentar. `GET /api/users/{uid}/` d'un altre usuari només retorna `{uid, username, avatar_metadata}`.

Les pujades de fitxers (fotos de refugi, d'experiència i avatar) **no** passen pel backend en multipart: demana `POST /api/media/upload-intents/` (JSON), fes `PUT` a la URL prefirmada de R2 amb el `Content-Type` retornat i confirma amb `POST /api/media/upload-intents/confirm/` ([flux 3](../flows/03-refuge-media-upload.md)). Les experiències (`POST`/`PATCH /api/experiences/`) són només JSON.

## 3. Provar amb cURL
```bash
curl http://localhost:8000/api/health/                                   # públic → 200
curl http://localhost:8000/api/users/<uid>/                              # sense token → 401
curl -H "Authorization: Bearer <token>" http://localhost:8000/api/users/<uid>/   # → 200
curl -X PATCH -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
     -d '{"username": "nou_nom"}' http://localhost:8000/api/users/<uid>/   # només el propi uid
```

## 4. Provar amb Swagger
1. `http://localhost:8000/swagger/` → botó **Authorize**.
2. Valor: `Bearer <token>` → *Authorize* → *Close*.
3. Obre l'endpoint → *Try it out* → *Execute*.

## Errors d'autenticació
| HTTP | Missatge (`message`) | Què fer |
|---|---|---|
| 401 | `Token d'autenticació no proporcionat` | Afegir el header |
| 401 | `Format de token invàlid` | Format exacte `Bearer <token>` |
| 401 | `Token expirat` | `getIdToken(true)` i reintentar |
| 401 | `Token invàlid` | Token d'un altre projecte Firebase o corrupte |
| 403 | (DRF) | L'`uid` de la URL no és el teu (`IsSameUser`) o no ets admin |
| 500 | — | Backend sense credencials de Firebase ([firebase-credentials.md](firebase-credentials.md)) |
| 500 | `{error, error_id}` a `DELETE /api/users/{uid}/` | Esborrat de compte: **torna a cridar el mateix `DELETE`**. Si R2 va fallar, no s'ha canviat res; si va fallar Firebase Auth, les dades ja són fora i el reintent retorna 204 i acaba d'esborrar el compte (el token continua vàlid mentre el compte existeixi). No facis `signOut` fins al 204 |

Llista completa: [flux 0 §Errors](../flows/00-auth-request-pipeline.md#errors).

## Errors amb codi (feature images)
Alguns 403/409 porten `{"error": "<codi>", "code": "<codi>", "message": "..."}` amb codi ∈ `user_blocked`, `age_not_confirmed`, `not_owner`, `underage`, `own_media`, `own_content`, `media_review_pending`, `already_reported`, `already_resolved`, `moderation_blocked`. El client ha de decidir pel camp `code` (o `error`), no pel text.
