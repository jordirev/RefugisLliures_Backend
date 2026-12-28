# Flux 15 — Firebase App Check

> **[FET]** comprovat al codi · **[INFERÈNCIA]** deducció · **[NO VERIFICAT]** depèn de config externa.

Crear un compte, pujar fotos, publicar i moderar només es pot fer des de l'app autèntica. L'app envia a la capçalera `X-Firebase-AppCheck` un token que Firebase signa després de comprovar l'app i el telèfon (Play Integrity) **[FET]** (`apps/core/app_check.py`).

## Què protegeix [FET]
Mètode i ruta, a `PROTECTED`:
- **Crear (`POST`):** compte, intents de pujada i confirmació, dubtes, respostes i rèpliques, experiències, reformes, propostes i acceptar-ne una de «per revisar».
- **Visites:** apuntar-s'hi i canviar-ne el nombre de persones (`POST` i `PATCH`). Desapuntar-se, no.
- **Moderació:** enviar denúncies, llistar-les i resoldre-les, els avisos de l'usuari, i aprovar o rebutjar propostes.

La resta no en demana: la resta de lectures (els refugis continuen oberts a tothom, decisió del PO, 26/12/2026), preferits, edicions i esborrats. Un `POST` nou que creï contingut s'ha d'afegir a `PROTECTED`.

## Modes [FET]
`APP_CHECK_MODE`, per defecte `off`. Un altre valor no deixa arrencar el servidor.

| Mode | Què fa |
|---|---|
| `off` | No comprova res (local, tests, e2e) |
| `observe` | Apunta al log `App Check (observe): <motiu> a <ruta>` i deixa passar |
| `enforce` | Respon 403 `app_check_failed` |

Motius: `missing` (sense capçalera), `invalid` (signatura, projecte o caducitat) i `unavailable` (no s'han pogut baixar les claus de Google; amb `enforce` també es rebutja).

**Abans d'`enforce`**, els usuaris han de tenir una versió de l'app que enviï el token. Web i iOS no n'envien.

## Com funciona [FET]
`AppCheckMiddleware` actua a `process_view`, després de la sessió (401) i del límit de peticions (429) i abans d'obrir la transacció. `firebase_admin.app_check` verifica el token amb les claus públiques de Google, que guarda 6 h en memòria: no cal cap credencial nova. El projecte ha de ser el mateix que el de `FIREBASE_SERVICE_ACCOUNT_KEY`.

## Què no cobreix
- **No identifica l'usuari ni dona permisos.** Un usuari real amb l'app autèntica continua tenint només els seus.
- **El mateix token serveix més d'un cop** durant 1 h: qui el tregui del seu telèfon el pot fer servir en un script fins que caduqui. El límit de peticions continua actuant.
- **El login**, que va directe a Firebase.

## Proves
- **API local, pytest i e2e:** `off`. No poden fallar per App Check, i tampoc el proven: del mode `enforce` se n'encarrega `apps/core/tests/`. El 26/12/2026 es van executar un cop els 540 e2e amb `enforce` i un token signat amb una clau de prova, enviat amb la mateixa regla que l'app (`needsAppCheck`), i van passar tots; sense token, crear un compte donava 403 **[FET]**.
- **Development build de l'app contra el servidor publicat:** cal el token de desenvolupador de Firebase al `.env` de l'app. No posis el servidor en `off` per fer proves.

Provar des de Postman, el token de desenvolupador i la configuració de la consola: `docs/integrations/firebase-app-check.md` del frontend.
