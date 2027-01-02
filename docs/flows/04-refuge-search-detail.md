# Flux 4 — Cerca, coordenades i detall de refugis

> **[FET]** comprovat al codi · **[INFERÈNCIA]** deducció · **[NO VERIFICAT]** depèn de config externa.
>
> **Migrat a PostgreSQL (chunk 2).** Aquest flux viu a l'app `apps/refuges` (`views.py` → `selectors.py` → models/ORM amb RLS). Ja no hi ha Firestore, cache Redis, DAO, controller ni les 15 estratègies de cerca: la cerca amb filtres és **una sola consulta SQL**. Disseny: [postgres-schema.md](../design/postgres-schema.md) §2.5-2.9, §4.1, §5.2-5.3.

## Endpoints (`apps/refuges/views.py`, rutes a `apps/refuges/urls.py`)
| Mètode | URL | Vista | Permisos |
|---|---|---|---|
| GET | `/api/refuges/` (sense filtres → punts del mapa) | `RefugeCollectionAPIView.get` | públic; el token és opcional i desbloqueja `images_metadata` (i `visitors` per als admins) |
| GET | `/api/refuges/?all=1` (tots els refugis complets, també els que no tenen altitud, en una sola petició) | idem | idem |
| GET | `/api/refuges/?name=&type=&condition=&places_min=&places_max=&altitude_min=&altitude_max=` | idem | idem |
| GET | `/api/refuges/{id}/` | `RefugeDetailAPIView.get` | públic; l'`id` és un UUID (qualsevol altre format → 404) |
| GET | `/api/refuges/{id}/renovations/` | `apps.renovations.views.RefugeRenovationsAPIView.get` (chunk 5; ruta a `refugis_lliures/urls.py`; [flux 7](07-renovations.md)) | IsAuthenticated |

**Idioma**: `description` surt en l'idioma d'`Accept-Language` (`ca`, `es`, `en`, `eu`, `gl`, `oc`, `pt` o `fr`, el del catàleg); sense capçalera, amb un altre idioma o si la traducció falta o és d'un text anterior, el text original. Les respostes amb descripcions porten `Vary: Accept-Language`.

Taules: `refuges.refuges` (+ `refuge_amenities` 1-1, `refuge_links` amb PK `url`, `refuge_media`) i el catàleg `refuges.refuge_types` (FK de `refuges.type`). No hi ha vista `refuge_map`: la llista sense filtres és una consulta directa a `refuges.refuges` (disseny §5.3, recepta 5). Lectura pública per RLS (`USING (true)`); els mitjans només visibles per a tothom (la resta, autor i admin).

## Diagrama

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant V as RefugeCollectionAPIView
    participant S as RefugiSearchFiltersSerializer
    participant SEL as selectors
    participant DB as PostgreSQL (rol app + RLS)

    C->>V: GET /api/refuges/?filters (Bearer opcional)
    V->>S: valida query params
    S-->>V: errors → 400
    alt sense filtres actius ni all=1
        V->>SEL: list_map_points()
        SEL->>DB: SELECT id, name, coord, ST_GeoHash(coord::geometry, 5) FROM refuges.refuges ORDER BY name, id   (1 consulta, sense joins)
        V-->>C: 200 {count, results:[{id, name, coord, geohash}]}
    else amb filtres o all=1
        V->>SEL: search_refuges(filters, language) + covers_by_refuge(filters, rows, viewer, admin)
        SEL->>DB: Q1: una fila plana per refugi (description només en l'idioma demanat, ST_X/ST_Y, amenities amb JOIN, ARRAY(links)) amb WHERE (nom trigram, type, places, altitude, round_half_even(condition))
        opt autenticat
            SEL->>DB: Q2: la foto més recent de cada refugi trobat (covers_by_refuge, DISTINCT ON); la resta, al detall i a /media/
        end
        V-->>C: 200 {count, results:[row_to_dict]}
    end
```

## Passos
1. **Validació** — `RefugiSearchFiltersSerializer` (`apps/refuges/serializers.py`): `type` CSV contra el catàleg `refuges.refuge_types` (afegir un tipus és un `INSERT`, no canvia el codi); `condition` CSV ∈ {0,1,2,3}; `places_*` entre 0 i 2³¹−1; `altitude_*` 0–8848 i min ≤ max. Filtres buits (`?name=&type=`) = sense filtres. `all=1` sense filtres dona el catàleg sencer amb el format de la cerca i ordenat per nom i id; amb filtres no canvia res, i qualsevol altre valor s'ignora. Una API anterior també l'ignora i torna els punts del mapa: el client ho nota perquè els elements porten `geohash` i no `type`. Compta al límit `catalog`, com qualsevol `GET /api/refuges/`.
2. **Sense filtres** — `selectors.list_map_points()` fa una consulta directa a `refuges.refuges` (`id, name, coord`, `geohash = ST_GeoHash(coord::geometry, 5)` com a anotació; recepta 5 del disseny): 1 consulta, sense joins ni vista. La resposta ja **no** porta `surname`. Substitueix el document `coords_refugis` de Firestore.
3. **Amb filtres** — `selectors.search_refuges` (`search_queryset`):
   - `name`: parcial, sense accents ni majúscules i **també sobre `surname`** (àlies). Usa `core.norm_name` (unaccent + lower, `IMMUTABLE`) amb `pg_trgm`: `norm_name(name) % q` (similitud ≥ 0,3) **o** `LIKE '%q%'`, per als dos camps; ordena per similitud descendent, nom i id. S'usen els índexs `refuges_name_trgm_gin` i `refuges_surname_trgm_gin` (`BitmapOr`; cada braç de l'àlies porta `surname IS NOT NULL` perquè el planificador pugui usar l'índex parcial). Els comodins (`%`, `_`, `\`) de l'usuari s'escapen.
   - `type IN (…)`, `places >=/<=`, `altitude >=/<=` (els `NULL` no compleixen cap rang) — tot al `WHERE`.
   - `condition IN (…)` sobre `core.round_half_even(condition)` (0–3); els refugis sense valoració (`NULL`) no coincideixen amb cap filtre.
   - Els serveis (`info_comp`) venen del `JOIN` amb `refuge_amenities`; els enllaços, d'un `ARRAY(subconsulta)` ordenat per `position`: cap consulta addicional per refugi.
4. **Serialització** — `row_to_dict` (`apps/refuges/serializers.py`) fa la resposta directament de cada fila de `refuge_rows`, sense models, GEOS ni serialitzador. La traducció i el seu hash es comproven al SQL (`_description_in`), i de la BD només surt un idioma. `RefugiSerializer` descriu la mateixa forma per a Swagger i per a la foto de les propostes (amb `refuge_to_dict`); `test_fast_responses.py` comprova que els dos camins donen els mateixos bytes, i un camp nou s'ha d'afegir a tots dos. `description` en l'idioma de la petició (`translations.py`); `coord` → `{lat, long}`; `info_comp` → 12 enters 0/1; `condition` → **enter arrodonit half-to-even** (`round()` de Python, el mateix que `core.round_half_even`) o `null`; `modified_at` ISO; `surname` no s'emet mai, ni `remarque` (columna eliminada, decisió S-6 del PO). Anònim: sense `images_metadata` ni `visitors`. Autenticat: `images_metadata` (mitjans visibles + propis; tots per a admins). **`visitors` només per als admins** (hi serà la llista de `user_visited_refuges` quan arribi el chunk 3; fins llavors és sempre `[]`).
   **Catàleg en memòria** (`apps/refuges/catalog.py`): per a `all=1` i `altitude_min=0` sense cap altre filtre, el procés guarda el JSON públic de cada refugi, un joc per idioma (uns 1,6 MB cadascun). A cada petició demana a la BD una empremta (≈2 ms): arrencada del servidor + recompte i suma de hash de `(ctid, xmin)` de `refuges`, `refuge_amenities` i `refuge_links`. Si no és idèntica, ho torna a llegir tot. No té temps de caducitat: caduca amb qualsevol canvi, a la petició següent.
   - **No pot servir dades velles**: Postgres no modifica una fila, en crea una versió amb un `xmin` nou que no es repeteix; esborrar canvia el recompte. Restaurar una còpia o una branca de Neon reinicia el servidor, que també és a l'empremta. En rellegir, l'empremta es demana abans i després, i només es desa si és la mateixa.
   - **Mai hi ha res d'un usuari**: les fotos i els enllaços signats es demanen i es fan a cada petició, amb la RLS de qui pregunta. Un admin (`visitors`) i els altres formats (`text/html`, `indent`) no hi passen.
   - Una taula nova que surti a la resposta pública s'ha d'afegir a `FINGERPRINT_SQL`.
5. **Detall** — `selectors.get_refuge_row(id, language)` + `row_to_dict`, com la llista: 1 consulta (refugi + amenities + enllaços, amb la descripció en un sol idioma); `get_refuge(id)`, que torna el model sencer, només el fan servir les propostes; +1 de mitjans si és autenticat; un admin hi suma +1 a qualsevol ruta (el hook de RLS mira si el seu compte està bloquejat) i +1 dels visitants al detall. Pressupost: llista sense filtres 1 · amb filtres 1 (+1 autenticat) · catàleg sencer 1, o 3 si ha canviat (+1 autenticat) · detall 1 (+1 autenticat). Els tests ho comproven (`apps/refuges/tests/integracio/test_query_counts.py`).

## Errors
| Cas | HTTP |
|---|---|
| Query params invàlids | 400 `{error:'Invalid query parameters', details}` |
| Refugi no trobat, o `id` que no és un UUID (p. ex. un ID antic de Firestore) | 404 `{error:'Refugi not found'}` |
| Error intern | 500 `{error:'<missatge específic>', error_id:'<uuid>'}` (p. ex. "Error de base de dades en cercar refugis", "Error en generar la URL de la imatge"); el mateix `error_id` és al log amb la traça; no s'exposa mai el text de l'excepció (`apps.core.errors.server_error`) |

## Canvis respecte al flux antic (decisions del PO, chunk 2)
- IDs: UUID v7 (string opac per al frontend).
- `condition`: s'hi desa la mitjana decimal; es mostra i es filtra arrodonida half-to-even; el filtre accepta 0–3 (abans 0–2 i només enters exactes).
- `visitors`: només admins. `surname`: només per cercar. La llista sense filtres ja no porta `surname` i cap resposta porta `has_filters` (el frontend no el llegeix: `{count, results}`).
- Cerca per nom parcial i sense accents (B2 resolt: el DAO antic assumia nom únic i la cerca era exacta).
- `remarque`: la columna s'ha eliminat; ja no s'emet al detall (el frontend no la llegeix).
- Cap cache Redis per a refugis: les llistes ja no cal invalidar-les quan una proposta aprovada modifica un refugi (escriu directament a PostgreSQL, [flux 5](05-refuge-proposals.md)).

## Gotchas
- `GET /refuges/{id}/renovations/`: des del chunk 5 és a PostgreSQL i llegeix `?active_only=` (D32: `true`/`1` només vigents; per defecte totes); refugi inexistent → 404 ([flux 7](07-renovations.md)) **[FET]**.
- Cap domini consulta ja el catàleg antic de Firestore: el `RefugiLliureDAO` ha desaparegut al chunk 11 (D43) i la moderació comprova els refugis a PostgreSQL.
- `load_refuges` és d'un sol ús: vegeu [local-setup](../guides/local-setup.md).

## Altitud (RGPD)

`GET /api/refuges/elevation/?lat=&lng=` (autenticat) retorna `{elevation: <m>|null}`. La crida la fa el servidor a Open-Elevation i, si falla, a Open-Meteo (`apps/refuges/elevation.py`, 2,5 s per proveïdor, 5 s en total, i com a molt 64 KiB de resposta) perquè el client no exposi la seva IP a tercers; només s'hi envien les coordenades. Open-Meteo és gratuït només per a ús no comercial (sense anuncis ni subscripcions) i l'app l'ha de citar junt amb Copernicus. **[FET]**
