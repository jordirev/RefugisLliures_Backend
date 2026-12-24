"""
Suport dels tests e2e (peticions HTTP reals contra un servidor engegat). Guia: docs/guides/e2e.md.

- `services`: engega el que cal (Firebase Auth Emulator, un R2 simulat, el servidor de Django) i ho atura.
- `tokens`: tokens d'usuari i d'admin de l'emulador, renovats sols.
- `client`: client HTTP per usuari.
- `plugin`: fixtures de pytest (`anonymous`, `make_user`, `admin`, `make_refuge`...).

La comanda `python manage.py e2e [apps]` ho lliga tot amb les seeds.
"""
