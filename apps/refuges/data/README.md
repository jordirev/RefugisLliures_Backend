# Catàleg de refugis

| Fitxer | Què és |
|---|---|
| `final_data_refuges.json` | El catàleg complet: 1.497 refugis amb la descripció en francès, català, castellà, anglès, basc, gallec, aranès i portuguès. El llegeixen `load_refuges` (BD nova) i les migracions `refuges.0004_catalog_2026_12`, `refuges.0005_basque_descriptions` i `refuges.0010_galician_aranese_portuguese` (BD ja carregada). |
| `canvis_2026_12.json` | Què ha canviat d'identitat respecte del catàleg anterior (1.542 refugis). Només el llegeix la migració. |

No s'editen a mà: es generen al repositori [tractament-dades-refugis](https://github.com/jordirev/tractament-dades-refugis), que hi té les fonts, els textos originals i els scripts.

## Què va canviar el desembre de 2026
- **Descripcions.** Cada refugi tenia una descripció feta amb textos solts de les dues webs d'origen (refuges.info i pyrenees-refuges). Ara en té una de sola, sense repeticions, amb tot el que deien les fonts, i traduïda (`description_translations`).
- **4 refugis nous** surten de separar-ne d'altres que s'havien fusionat per error. 24 registres duplicats s'han unit amb el seu.
- **25 refugis surten** perquè les fonts diuen que ja no existeixen o que només en queden les ruïnes.
- **Camps corregits amb les fonts:** tipus, places, equipament, municipi i departament de tots els refugis, i la posició i l'altitud d'uns quants.
- **7 refugis d'emergència** (`emergence`): els que tenen un enllaç de la FEEC, el Mataró (Jardí Mataró) i el de Baborte (Cinquantenari). A les BD ja carregades els hi posa `refuges.0007_emergency_refuges`.

## `canvis_2026_12.json`
- `surten`: refugis de l'anterior catàleg que ja no hi són. `motiu` és `duplicat` (`de` diu amb quin s'ha unit) o `desaparegut` (`explicacio` en dona la raó). S'identifiquen pels enllaços.
- `enllacos_moguts`: enllaços que han passat d'un refugi a un altre. La migració no els fa servir per reconèixer cap refugi.
