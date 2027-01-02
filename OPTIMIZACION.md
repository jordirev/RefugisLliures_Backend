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

| # | Tasca | Per què | Estat |
|---|---|---|---|
| B1 | Llista sencera de refugis: una sola petició, només l'idioma demanat, sense recalcular el que és igual per a tothom | 6–8 s cada cop que s'obre l'app, i bloqueja la resta de peticions | ○ |
| B2 | Signar els enllaços de les fotos amb menys CPU | Més de la meitat de B1 i gairebé tot el cost de la fitxa | ○ |
| B3 | Demanar els autors de cop | L'app fa una petició per cada autor d'experiència | ○ |
| B4 | Arrencada: compilar abans i no carregar el que no cal | 12 s cada cop que l'API es desperta | ○ |
| B5 | Processar fotos amb menys CPU | 4 s per foto a Render, una darrere l'altra | ○ |
| B6 | Atendre més d'una petició alhora | Mentre es processa una foto, ningú més rep resposta | ○ |
| B7 | No portar de Neon les traduccions que no es fan servir (preferits, visitats, fitxa…) | 5 GB de sortida al mes en el pla gratuït | ○ |
| B8 | Tests més ràpids | 4 min 44 s cada vegada | ○ |
| B9 | Paginació: avaluar a partir de quina mida cal | Cap llista té límit | ○ |
