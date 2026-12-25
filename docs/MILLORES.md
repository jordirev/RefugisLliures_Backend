# Millores previstes

Idees acceptades pel PO que encara no s'han fet. Els errors i el deute tècnic són a [TECH_DEBT.md](TECH_DEBT.md).

El 25/12/2026 s'ha comparat el [document d'arquitectura](migration/arquitectura-neon-cloudrun-upstash.md) (i `PLAN.md`, `PROGRESS.md` i el [disseny de la BD](design/postgres-schema.md)) amb el codi, els workflows de GitHub i la BD `dev`. El que faltava és aquí; el que ja està fet, al final.

| # | Millora | Per què | Mida |
|---|---|---|---|
| **Abans de tenir usuaris reals** | | | |
| 1 | [Engegar les tasques diàries](#1-engegar-les-tasques-diàries) (visites i neteges) | Estan aturades: les visites no passen a «visitats» i no s'esborra res del que caduca | Petita |
| 2 | [Límit de peticions amb Upstash](#2-límit-de-peticions-amb-upstash) | Res no impedeix que un usuari saturi el servidor | Mitjana |
| 3 | [Logs, monitors i alarmes amb Axiom](#3-logs-monitors-i-alarmes-amb-axiom) | Avui només es veu un problema mirant els logs de Render a mà | Petita |
| 4 | [Còpies de seguretat pròpies](#4-còpies-de-seguretat-pròpies) | No n'hi ha cap fora de Neon | Petita |
| 5 | [Configuració segura per defecte](#5-configuració-segura-per-defecte) | Si falta una variable, l'API arrenca oberta i en mode de depuració | Petita |
| 6 | [Privacitat i contractes](#6-privacitat-i-contractes) | RGPD | Gestió |
| **Quan creixi** | | | |
| 7 | [Llista de refugis des d'un CDN](#7-servir-la-llista-de-refugis-des-dun-cdn) | El mapa carrega més de pressa i el servidor envia moltes menys dades | Mitjana |
| 8 | [Processar les fotos fora de l'API](#8-processar-les-fotos-fora-de-lapi) | Diverses pujades alhora omplen la memòria i aturen l'API | Gran |
| 9 | [Servidor definitiu](#9-servidor-definitiu) | Render gratuït s'adorm i té 512 MB | Mitjana |
| 10 | [Paginar les llistes](#10-paginar-les-llistes) | Cap llista no té límit | Mitjana |
| 11 | [Cua d'esborrat de fitxers a R2](#11-cua-desborrat-de-fitxers-a-r2) | Si R2 falla, poden quedar fitxers orfes | Mitjana |
| 12 | [Estalviar respostes repetides](#12-estalviar-respostes-repetides) | L'app torna a baixar el que ja té | Petita |
| 13 | [Prova d'estrès](#13-prova-destrès) | No sabem quants usuaris alhora aguanta el servidor, només en tenim estimacions | Petita |

## Abans de tenir usuaris reals

### 1. Engegar les tasques diàries

Les quatre tasques **ja estan programades al codi**, dins del workflow `process-visits.yml` (cada dia a les 3:00 UTC), però no s'executen: el workflow està desactivat a GitHub.

| Tasca | Què fa |
|---|---|
| `process_yesterday_visits` | Apunta els refugis de les visites d'ahir a «visitats» i esborra les visites de fa més de 12 mesos |
| `purge_upload_intents` | Esborra les pujades a mitges caducades (1 dia) i els seus fitxers de `quarantine/` a R2 |
| `purge_audit_logs` | Esborra els registres d'auditoria de més de 365 dies (5 anys si tenen retenció legal) |
| `purge_moderation` | Esborra les denúncies i els avisos resolts fa més de 24 mesos (5 anys si tenen retenció legal) |

Cap tasca esborra refugis.

**Què falta:** el secret `DATABASE_URL_APP`, reactivar el workflow i, per a les tres neteges, la variable `PURGES_ENABLED=true` (TECH_DEBT U3 i R18). Els secrets `R2_*` ja hi són. Alternativa: programar-les al servidor definitiu (punt 9).

**A decidir:** a quina BD s'executen. El workflow fa servir la de producció, però l'API publicada encara fa servir `dev`. I, abans d'engegar `purge_moderation`, quant es guarden els fitxers de `moderation-hold/`, que ara no caduquen mai (R28).

També cal treure o actualitzar `ping-website.yml`: està desactivat i crida una adreça antiga.

### 2. Límit de peticions amb Upstash

Upstash només s'havia previst per a això: comptar peticions per usuari (o per IP, sense sessió) i rebutjar les que passen del límit. No n'hi ha res al codi. L'únic límit que existeix és el de 40 pujades pendents per usuari.

- Límits més estrictes a les escriptures: propostes (R22), denúncies (R24), pujades, confirmacions (I1) i alta d'usuari.
- Si Upstash no respon, la petició ha de passar (*fail-open*).
- El pla gratuït previst inclou 500.000 comandes al mes, suficient per a uns 1.500 usuaris actius segons el §7 de l'arquitectura.
- Amb un sol procés, com ara, el comptador es podria desar en memòria i ajornar Upstash fins que hi hagi més d'una instància.

### 3. Logs, monitors i alarmes amb Axiom

Enviar els logs de Render a Axiom i crear-hi avisos. Substitueix el Cloud Monitoring que preveia el §5.5 de l'arquitectura, pensat per a Google Cloud.

- **Preu:** pla Personal gratuït: 500 GB al mes de càrrega, 25 GB desats, 30 dies de retenció, 3 monitors, 1 usuari i avisos per correu o Discord (consultat el 25/12/2026).
- **Els 3 monitors proposats:** errors 5xx, temps de resposta alt (sobretot a `upload-intents/confirm` i a la llista de refugis) i reinicis per falta de memòria.
- **Dades fora de la UE:** el pla gratuït només ofereix servidors als Estats Units, i l'arquitectura demana que les dades siguin a la UE. El log d'accés ja no porta IP, UID ni cerques; abans d'enviar-los cal repassar també els logs d'errors.
- Render ho permet des de *log streams*; en el pla Hobby s'hi envien els logs de tots els serveis de l'espai de treball.

També falten els avisos de consum de Neon i de la sortida de dades de Render (5 GB al mes inclosos).

### 4. Còpies de seguretat pròpies

El §4.4 preveia un `pg_dump` setmanal i xifrat cap a R2, a més de l'historial de Neon. No existeix. Cal programar-lo, desar-lo en un bucket a part, decidir quantes còpies es guarden i **provar una restauració**.

### 5. Configuració segura per defecte

Sense variables d'entorn, `settings.py` arrenca amb `DEBUG=True`, `ALLOWED_HOSTS='*'`, CORS obert i galetes no segures; el middleware CSRF està comentat encara que l'admin de Django és publicat, i no hi ha HSTS (TECH_DEBT M11). Cal que per defecte sigui segur i que el desenvolupament sigui l'excepció. També:

- fallar en arrencar si falta la BD, en lloc de caure a SQLite (P3);
- comprovar que la sessió no s'ha revocat en esborrar el compte (avui només es fa amb els administradors);
- límit de longitud als textos de les reformes (RN1) i aïllar ffmpeg (R29).

### 6. Privacitat i contractes

No es pot comprovar des del codi; ho ha de confirmar el PO: contracte de tractament de dades (DPA) amb cada proveïdor, R2 amb ubicació a la UE, termes i política de privacitat amb la llista de proveïdors (també Render i Axiom), i assessorament legal sobre els terminis de retenció. L'escaneig de contingut il·legal amb un domini propi té la seva [guia](guides/cloudflare-domain-csam.md), també pendent.

## Quan creixi

### 7. Servir la llista de refugis des d'un CDN

**Ara:** cada cop que l'app necessita tots els refugis, els demana al backend. La resposta ocupa uns 415 KB comprimits sense fotos (mesurat el 25/12/2026) i compta dins dels 5 GB de sortida al mes que inclou Render.

**Proposta:** desar la llista com un fitxer a R2, servir-la amb el CDN de Cloudflare i regenerar-la quan canviï. La descàrrega ja no passaria pel backend. L'arquitectura ja ho preveia per al mapa ([§3.4](migration/arquitectura-neon-cloudrun-upstash.md)): bucket públic a part, fitxer versionat i un `manifest.json` petit que diu quina és la versió actual.

**A decidir o resoldre abans:**
- **Contingut.** El pla només hi posava coordenades, nom, tipus i estat. L'app actual també fa servir la resta de dades per filtrar i per a les targetes, i la descripció depèn de l'idioma.
- **Fotos de portada.** Ara només les reben els usuaris amb sessió, amb enllaços signats que caduquen al cap d'1 h, i per això no es poden desar en un fitxer fix. Cal decidir si les portades passen a ser públiques o si es demanen a part.
- **Dades de cada usuari.** Les fotos pròpies pendents de revisió i els `visitors` que veuen els admins no hi poden anar.
- **Quan es regenera.** En aprovar una proposta o canviar la condició d'un refugi i, si hi ha portades, també en publicar, amagar o esborrar una foto.

### 8. Processar les fotos fora de l'API

Avui cada foto i vídeo es processa dins de la mateixa petició (I1). El 25/12/2026, quatre confirmacions alhora van superar els 512 MB de Render i van reiniciar l'API.

1. **Pas curt:** processar-les d'una en una dins de l'API. Evita gairebé tots els pics de memòria, però qui puja fotos alhora s'espera.
2. **Pas llarg:** el que preveia l'arquitectura, una cua (Cloud Tasks) i un servei a part (`media-worker`). L'app haurà de mostrar la foto com a «processant».

### 9. Servidor definitiu

L'arquitectura preveia Cloud Run; després es va obrir la porta a Oracle (PO, 30/10/2026) i avui l'API publicada és a Render gratuït. El Dockerfile amb GDAL ja existeix i el CI el prova. Falta triar on va, fer-la servir la BD `production` i desar-hi els secrets. En canviar de servidor, cal decidir també els fils de gunicorn (RF1) i el pla de Neon (l'arquitectura proposava Launch, sense aturada per inactivitat).

### 10. Paginar les llistes

Es preveia paginació per cursor per a fotos, preferits, visitats i experiències, i no n'hi ha a cap llista. També convé als dubtes i respostes (D2) i a les reformes (RN1). Cal canviar l'app alhora.

**Prioritat del PO (25/12/2026): preferits i visitats**, les llistes de Desats. A visitats, l'app calcula el total i el refugi més alt amb la llista sencera i l'agrupa per any de la visita: amb pàgines, el servidor ha de donar aquestes dues dades i ordenar per la data de la visita. La llista de tots els refugis no es pagina: l'app la necessita sencera per al mapa i la cerca.

### 11. Cua d'esborrat de fitxers a R2

El disseny de la BD preveia una taula (`media_deletion_queue`) amb els fitxers per esborrar i una tasca cada 5 minuts. Es va ajornar expressament (D40): ara els fitxers s'esborren dins de la mateixa petició. Resoldria R9, R16, R21, R27 i PR5, i permetria reintentar sol l'esborrat d'un compte.

### 12. Estalviar respostes repetides

Capçaleres `ETag` i `Cache-Control` al detall i a les llistes, perquè l'app no torni a baixar el que no ha canviat. Les respostes amb fotos porten enllaços signats nous cada cop, de manera que l'`ETag` s'ha de calcular sense aquests enllaços.

### 13. Prova d'estrès

Simular molts usuaris alhora i mesurar el temps de resposta (P50, P95 i P99), les peticions per segon i el percentatge d'errors. Convé fer-la abans de triar el servidor definitiu (punt 9), perquè diu quina mida cal, i repetir-la després dels punts 7 i 8 per veure què s'hi guanya.

- **Eina proposada:** [k6](https://grafana.com/docs/k6/latest/), amb un script al repositori. El P99 no surt al resum per defecte: s'ha d'afegir a `summaryTrendStats`. Alternatives: Locust (Python) i Artillery.
- **Què es prova:** llista de refugis, detall, fotos d'un refugi i, a part, pujar i confirmar fotos, que és el que més memòria fa servir.
- **Com:** pujar els usuaris a poc a poc fins que el P95 o els errors passin d'un límit. Per exemple, P95 de 2 s o més d'un 1 % d'errors; els límits els ha de decidir el PO.
- **On:** en local o en un entorn de proves amb la mateixa memòria i CPU que el servidor real, amb una BD i un bucket de proves. **No contra l'API publicada:** gastaria la sortida de dades inclosa a Render (5 GB al mes), la podria fer caure i les fotos de prova anirien a l'R2 real.

## Què ja està fet del pla d'arquitectura

- **Base de dades:** tot el domini és a Neon amb PostGIS, `pg_trgm` i `unaccent`; claus foranes i cascades, dues vegades la mateixa visita o aprovació impossibles, preferits i participants en taules, comptadors calculats, índexs geogràfics i de noms, dos rols (`app` i `migrator`), RLS i TLS obligatori.
- **Neteja:** Firestore i Redis ja no hi són, ni la cache de dades.
- **Seguretat:** propietat comprovada als serveis, sessions revocades detectades als administradors, esborrat de compte en una sola transacció, llista de hashes prohibits a la BD, mida màxima de petició.
- **Mitjans:** pujada directa a R2 amb quarantena, neteja de metadades i enllaços signats.
- **Altres:** health check amb Postgres, altitud demanada des del backend, avís de refugis semblants a menys de 500 m, imatge Docker amb GDAL.

No s'han comptat com a pendents les funcions noves del Trello que el document només esmenta (pobles i pics, punts d'aigua, fòrum, meteo, notificacions).
