# Flux 16 — Notificacions push

> **[FET]** comprovat al codi · **[INFERÈNCIA]** deducció · **[NO VERIFICAT]** depèn de config externa.

Avisos al mòbil encara que l'app estigui tancada, amb Firebase Cloud Messaging (`apps/notifications`). De moment, només Android **[FET]**.

## Què s'avisa [FET]
| Tipus (`Kind`) | Quan | Qui el rep | `path` (pantalla de l'app) |
|---|---|---|---|
| `renovation_changes` | Canvien les dates d'una reforma | Els apuntats | `reforma/<id>` |
| `renovation_changes` | S'anul·la una reforma | Els apuntats | `reformes` |
| `renovation_on_visit` | Es crea una reforma, o en canvien les dates, i cau en una visita | Qui té la visita al refugi | `reforma/<id>` |
| `renovation_joined` | Algú s'apunta a una reforma | Qui l'ha creada | `reforma/<id>` |
| `renovation_finished` | S'acaba una reforma, a mà o per data ([flux 7](07-renovations.md)); demana fotos de com ha quedat | Qui l'ha creada i els apuntats | `reforma/<id>` |
| `doubt_answers` | Responen un dubte | Qui l'ha preguntat | `refugi/<id>?section=doubts` |
| `proposals` | Es puja una proposta feta sense connexió i cal revisar-la (`to_check`, [flux 5](05-refuge-proposals.md)) | Qui l'ha enviada | `proposta/<id>` |
| `proposals` | S'aprova o es rebutja una proposta | Qui l'ha enviada | `proposta/<id>` |
| `moderation` | Es retira un contingut | L'autor | `avisos` |

Ningú rep avisos del que fa ell mateix, llevat de `renovation_finished`, que també va a qui l'acaba: li demana les fotos. Les reformes passades no n'envien cap més.

## Endpoints [FET]
`IsAuthenticated + HasProfile + IsSameUser`.
- `PUT /api/users/{uid}/push-devices/` `{token}` → 204. Registra el mòbil. Un token és d'un sol compte: si n'entra un altre, hi passa. Com a màxim 10 mòbils per compte. En registrar-ne un, s'esborren tots els que fa més de 270 dies que no s'han connectat: FCM ja els dona per caducats.
- `GET /api/users/{uid}/notification-settings/` → `{<tipus>: bool, …}`, tots a `true` d'entrada.
- `PATCH` amb els tipus que canvien → el mateix objecte sencer.

## Com s'envia [FET]
`notify(...)` (`services.py`) es crida dins del service que fa el canvi. L'enviament va després del `COMMIT` i en un fil a part: si Firebase falla o triga, l'acció de l'usuari no se'n ressent. El text (`messages.py`) va en l'idioma del perfil de qui el rep.

- `path` ha de ser una ruta de `src/shell/navigation/linking.ts` de l'app.
- Un token que Firebase dona per mort (`Unregistered`, `SenderIdMismatch`) s'esborra.
- No hi ha reintents ni cua: si el procés es reinicia mentre envia, l'avís es perd. El contingut continua a l'app.

Una comanda no pot fer servir `notify`: el fil a part moriria amb el procés. `close_ended_renovations` crida `deliver`, que envia abans de tornar **[FET]**.

## En eliminar el compte
L'esborrat treu els tokens i, després, `forget_installations` demana a Firebase que esborri la instal·lació de cada mòbil del compte (`instance_id.delete_instance_id`), en un fil a part. L'app ja ho fa amb el mòbil des d'on s'elimina ([flux 13 de l'app](https://github.com/jordirev/RefugisLliures_Frontend/blob/develop/docs/flows/13-push-notifications.md)); això cobreix els altres. Si l'identificador ja no hi és, no passa res **[FET]**.

L'identificador són els 22 caràcters de davant dels dos punts del token de FCM **[INFERÈNCIA]**: Google no ho documenta. Si canviés el format, no s'esborraria i no hi hauria cap error. Google triga fins a 180 dies a completar l'esborrat.

## Afegir un avís
Un `Event` amb els textos a `messages.py`, la crida a `notify` i, si és d'un tipus nou, el `Kind` (migració pel `CHECK`) i el seu interruptor a l'app.

## Configuració
Fa servir la mateixa `FIREBASE_SERVICE_ACCOUNT_KEY` que l'autenticació. Cal l'API «Firebase Cloud Messaging API (V1)» activada al projecte **[NO VERIFICAT]**. Als tests, `push_queue` (`conftest.py`) recull els enviaments i no en surt cap.

**Aplica la migració de `notifications` abans de desplegar el codi** (GOTCHAS #105).
