# Millores previstes

Idees acceptades pel PO que encara no s'han fet. Els errors i el deute tècnic són a [TECH_DEBT.md](TECH_DEBT.md).

| # | Millora | Per què | Estat |
|---|---|---|---|
| 1 | [Servir la llista de refugis des d'un CDN](#1-servir-la-llista-de-refugis-des-dun-cdn) | L'app carrega el mapa més de pressa i el servidor envia moltes menys dades | Pendent |

## 1. Servir la llista de refugis des d'un CDN

**Ara:** cada cop que l'app necessita tots els refugis, els demana al backend. La resposta ocupa uns 415 KB comprimits sense fotos (mesurat el 25/12/2026) i compta dins dels 5 GB de sortida al mes que inclou Render.

**Proposta:** desar la llista com un fitxer a R2, servir-la amb el CDN de Cloudflare i regenerar-la quan canviï. La descàrrega ja no passaria pel backend. L'arquitectura ja ho preveia per al mapa ([§3.4](migration/arquitectura-neon-cloudrun-upstash.md)): bucket públic a part, fitxer versionat i un `manifest.json` petit que diu quina és la versió actual.

**A decidir o resoldre abans:**
- **Contingut.** El pla només hi posava coordenades, nom, tipus i estat. L'app actual també fa servir la resta de dades per filtrar i per a les targetes, i la descripció depèn de l'idioma.
- **Fotos de portada.** Ara només les reben els usuaris amb sessió, amb enllaços signats que caduquen al cap d'1 h, i per això no es poden desar en un fitxer fix. Cal decidir si les portades passen a ser públiques o si es demanen a part.
- **Dades de cada usuari.** Les fotos pròpies pendents de revisió i els `visitors` que veuen els admins no hi poden anar.
- **Quan es regenera.** En aprovar una proposta o canviar la condició d'un refugi i, si hi ha portades, també en publicar, amagar o esborrar una foto.
