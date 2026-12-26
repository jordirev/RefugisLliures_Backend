# Guia — Tests e2e

> **[FET]** comprovat al codi · **[INFERÈNCIA]** deducció · **[NO VERIFICAT]** depèn de config externa.

Els e2e fan **peticions HTTP reals** contra un servidor engegat i una base de dades real. No importen models ni toquen la BD: si un test passa, l'API funciona com la veuria l'app mòbil. Són a `apps/<app>/tests/e2e/`.

## Executar-los
Una sola comanda ho engega tot, executa els tests i ho deixa com estava:

```bash
pip install -r requirements-e2e.txt     # un sol cop
python manage.py e2e                    # totes les apps
python manage.py e2e visits doubts      # només aquestes
python manage.py e2e visits -k limits   # filtre de pytest per nom
```

Cal tenir Node (per a l'emulador de Firebase; si hi ha la comanda `firebase` instal·lada, es fa servir aquesta). A la primera execució `npx` descarrega `firebase-tools`.

Passos de la comanda (`apps/core/management/commands/e2e.py`) **[FET]**:

1. Comprova la BD: només un Postgres local o la branca `dev` de Neon. Amb producció falla sense fer res.
2. Pren l'empremta de totes les taules.
3. Carrega les [seeds](seeds.md) de les apps demanades.
4. Engega, tot a `127.0.0.1`: el Firebase Auth Emulator (port 9099; si ja n'hi ha un, el reaprofita), un R2 simulat (`moto`, 9010) i l'API (8020).
5. Executa pytest.
6. Esborra les dades de prova, compara l'empremta amb la inicial i atura el que ha engegat. Si una sola fila ha canviat, falla i diu a quina taula. Si l'execució passa per mitjanit, les dates de les seeds i les dels tests no coincideixen i `visits` pot fallar: repeteix-la.

El servidor dels e2e va sense límit de peticions i amb `APP_CHECK_MODE=off`: cap test no necessita token d'App Check ([flux 15](../flows/15-app-check.md#proves)).

Els logs de cada servei queden en una carpeta temporal que la comanda escriu a l'inici.

### Contra quina BD
| | Com |
|---|---|
| Neon `dev` | És el que fa per defecte amb `env/.env.development` (`NEON_BRANCH=dev`) |
| Postgres local | `USE_TEST_DATABASE=1` i les `TEST_DATABASE_URL_*` de [local-setup.md](local-setup.md) |

Contra `dev` se salten els tests que executen processos globals (el procés diari de visites, les purgues), perquè tocarien files que no són de prova.

## Tokens: no cal copiar-ne mai cap
La fixture demana els tokens a l'emulador i els renova sola quan falten menys de 5 minuts per caducar (`apps/core/e2e/tokens.py`). És segur perquè **[FET]**:

- L'emulador emet tokens **sense signatura**: el Firebase real els rebutja, així que no serveixen a producció.
- El servidor només els accepta amb `FIREBASE_AUTH_EMULATOR_HOST`, i es nega a arrencar si aquesta variable apunta fora de la màquina o si és a Render, Cloud Run o `PRODUCTION`.
- Les contrasenyes són aleatòries a cada execució i viuen només a la memòria. No hi ha cap credencial al repositori.

## Provar l'API a mà
```bash
python manage.py e2e --serve            # API i Swagger a http://127.0.0.1:8020 amb totes les dades de prova
python manage.py dev_token anna         # en un altre terminal: token d'1 h (també biel, carla, admin, sense-edat, bloquejat)
```
`Ctrl+C` atura els serveis i neteja la BD. Per escriure tests de pressa, deixa-ho engegat, exporta les tres variables `E2E_*` que escriu i executa `pytest apps/visits/tests/e2e`.

## Escriure'n un
```python
def test_no_es_pot_inscriure_dues_vegades(user, refuge):
    url = f'/refuges/{refuge}/visits/2030-01-01/'
    assert user.post(url, {'num_visitors': 1}).status_code == 201
    assert user.post(url, {'num_visitors': 1}).status_code == 400
```

| Fixture (`apps/core/e2e/plugin.py`) | Què dona |
|---|---|
| `anonymous` | Client sense token |
| `user` / `make_user()` | Usuari nou, donat d'alta per l'API |
| `seeded('anna')` | Usuari de les seeds (també `sense-edat`, `bloquejat`…) |
| `admin` | Administrador |
| `login(uid)` | Token d'un UID sense perfil a l'API |
| `refuge` / `make_refuge()` | Refugi nou, creat amb una proposta aprovada |
| `upload(client, 'refuge', refuge_id=…)` | Pujada completa: intent, `PUT` i confirmació |
| `manage('process_yesterday_visits')` | Executa una comanda (amb l'R2 simulat); només en local |

Regles:
- **Les seeds es llegeixen; el que un test modifica ho crea ell mateix.** Així l'ordre no importa.
- No comptis files globals: a `dev` hi ha dades reals.
- Els refugis de prova es diuen `[seed] …` (`make_refuge` ja ho fa). El cleanup es guia per aquesta marca.

El servidor dels e2e arrenca amb `RATE_LIMIT_ENABLED=false`: els tests creen molts usuaris seguits des de la mateixa IP.

Dins d'un `pytest` normal i a la CI, els e2e se salten.
