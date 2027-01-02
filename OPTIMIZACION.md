# Optimització — API

Llista de tasques ordenada pel que tarda cada cosa multiplicat per les vegades que passa. La part de l'app és a l'`OPTIMIZACION.md` del repositori de l'app. Estat: ○ pendent · ✱ en marxa · ✓ fet · ✗ descartat (amb el motiu).

## Com s'ha mesurat (2 de gener de 2027)

- **API publicada** (Render gratuït), només amb lectures públiques: 3 repeticions.
- **Render simulat**: la mateixa API en un contenidor amb 0,1 CPU i 512 MB. Dona els mateixos temps que la publicada en la llista sense sessió (1,8 s contra 2,0–3,0 s), i per això serveix per comparar.
- **Dades inventades** amb creixement: 1.497 refugis reals del catàleg, 2.000 usuaris, 6.200 fotos, 5.000 experiències. Un refugi «popular» té 300 experiències, 200 dubtes i 200 fotos.
- El temps de CPU es multiplica per uns 14 a Render. Amb la base de dades al costat, el que mana és la CPU, no les consultes.

## Mesures d'avui

| Què | Avui |
|---|---|
| API publicada adormida, primera resposta | 30,4 s |
| API publicada, llista sencera sense sessió (415 kB comprimida) | 2,0–3,0 s |
| Render simulat, llista sencera **amb sessió** i fotos (és el que demana l'app) | 6,2–8,4 s |
| Render simulat, arrencada del procés fins a la primera resposta | 11,7–14,1 s |
| Dades que surten de Neon cada cop que algú obre el mapa | 7,9 MB + fotos |
| Processar una foto ja comprimida per l'app | 293 ms de CPU (uns 4 s a Render) |
| Tests del backend | 4 min 44 s |

| Endpoint (CPU local, mediana de 5) | Consultes | CPU ms | kB |
|---|---|---|---|
| Llista completa amb sessió | 3 | 558 | 3.298 |
| Llista completa sense sessió | 2 | 159 | 1.643 |
| Experiències (refugi popular) | 5 | 58 | 315 |
| Fotos d'un refugi | 7 | 49 | 228 |
| Fitxa d'un refugi | 3 | 48 | 229 |
| Dubtes | 5 | 41 | 118 |
| Preferits (100) | 4 | 36 | 128 |
| Visitats (80) | 4 | 31 | 106 |
| Propostes (admin) | 3 | 23 | 606 |
| Mapa (punts) | 2 | 18 | 204 |
| La resta (perfil, visites, reformes, health) | 2–4 | 1–9 | < 91 |

## Tasques

| # | Tasca | Abans | Després | Ho nota una persona? | Estat |
|---|---|---|---|---|---|
| B1 | Llista sencera de refugis (`?all=1`, només l'idioma demanat, catàleg públic en memòria) | 5,7 s a Render simulat; 484 ms de CPU | 0,58 s; 32 ms | Sí, en obrir l'app | ✓ |
| B2 | Signar els enllaços de les fotos amb menys CPU: fitxa / fotos / experiències | 44 / 45 / 52 ms de CPU | 11 / 10 / 22 ms | A vegades, amb moltes fotos | ✓ |
| B3 | Demanar els autors de cop (`GET /users/?uids=`), 30 autors | 90 consultes, 1,7 s a Render simulat | 3 consultes, 0,07 s | Sí, als dubtes d'un refugi popular | ✓ |
| B4 | Arrencada del procés a Render simulat | 12–14 s | 7,7 s | Sí, quan l'API es desperta | ✓ |
| B5 | Primera foto després d'arrencar | 839 ms de CPU | 400 ms | A vegades | ✓ |
| B5b | La resta de fotos | 274 ms de CPU | igual | No | ✗ comprimir menys fa que la foto es vegi pitjor |
| B6 | Atendre més d'una petició alhora | 9,5 s d'espera mentre es confirmen 10 fotos | igual | Sí | ✗ no hi cap a 512 MB (TECH_DEBT I1); amb 1 GB, 0,1 s |
| B7 | Traduccions que surten de Neon: llista / preferits | 7,9 MB / 422 kB | 0 si el catàleg no ha canviat / 29 kB | No; allarga la quota gratuïta | ✓ |
| B7b | Dubtes (200 amb 400 respostes) | 36 ms de CPU | 15 ms | A vegades | ✓ |
| B8 | Tests (`scripts/dev/test_parallel.sh`) | 4 min 44 s | 1 min 34 s | Només qui programa | ✓ |
| B9 | Paginació | Cap llista paginada | igual | No, encara | ✗ de moment: vegeu avall |
| B10 | Índexs | Totes les consultes en fan servir quan toca, també amb 10 vegades més dades | igual | No | ✗ no en cal cap |

Les 19 respostes mesurades són idèntiques byte a byte a les d'abans.

## Quan creixi

- **Paginació**: una llista es comença a notar (0,5 s a Render) amb unes 350 experiències o dubtes, 250 preferits o 600 fotos. Cal fer-la quan un refugi real passi de 200 experiències o fotos. Ha de ser opcional (`?limit=&cursor=`): les apps instal·lades esperen la llista sencera.
- **Neon**: abans, 5 GB al mes donaven per a unes 600 obertures. Ara el catàleg només es torna a llegir quan canvia o quan el procés arrenca.
- **Render**: cada obertura envia la llista comprimida, uns 0,4 MB avui i 0,7 MB amb fotos a tots els refugis. Els 5 GB gratuïts donen per a unes 7.000–12.000 obertures al mes.
- **Upstash com a memòria cau**: no cal. Amb un sol procés, la memòria del procés fa la mateixa feina sense cap petició de més. Tindria sentit amb diversos servidors.
- **El límit que queda és la CPU**: 0,1 CPU al pla gratuït. Cada foto hi costa de 5 a 6 s.
