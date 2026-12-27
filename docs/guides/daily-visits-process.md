# Guia — Executar el procés diari de visites

> **[FET]** comprovat al codi · **[INFERÈNCIA]** deducció · **[NO VERIFICAT]** depèn de config externa.
> Què fa el procés i els seus bugs: [flux 6](../flows/06-refuge-visits.md). On s'executa: [render-deploy-ci §Tasques programades](../integrations/render-deploy-ci.md#tasques-programades-què-està-actiu).

`process_yesterday_visits` (`apps/visits/management/commands/`, chunk 4) agafa les visites d'**ahir** (hora de Madrid, `get_madrid_today()`): copia els participants a **`users.user_visited_refuges`** (una `INSERT ... SELECT ... ON CONFLICT`, idempotent), amb el dia de la visita a `visited_on`, i **purga les visites de més de 12 mesos** (§8.3). Tot dins `system_context()` i només contra PostgreSQL: ja no toca Firestore. Les visites amb participants no s'esborren fins a la purga **[FET]**.

## Opció A — GitHub Actions (mecanisme real)
- Workflow `.github/workflows/process-visits.yml`, cron `0 3 * * *` (UTC). Instal·la GDAL, que `django.contrib.gis` necessita per arrencar **[FET]**.
- El mateix workflow executa després les tres purgues (`purge_upload_intents`, `purge_audit_logs`, `purge_moderation`), **només si** el repositori té la variable `PURGES_ENABLED=true` (Settings → Secrets and variables → Actions → Variables). Per defecte estan apagades perquè esborren dades de producció. `purge_upload_intents` i `purge_moderation` necessiten també els secrets `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_ENDPOINT` i `R2_BUCKET_NAME`: sense ells aquells passos fallen (no esborren cap fitxer) i l'altra purga s'executa igualment **[FET]**.
- Execució manual: GitHub → **Actions** → *Process Yesterday Visits* → **Run workflow** (`workflow_dispatch`).
- El procés de visites només necessita `DATABASE_URL_APP` (PostgreSQL; el workflow ja la declara des de `secrets.DATABASE_URL_APP`). **U3 ajornat (D29)**: el PO encara no ha creat el secret de GitHub i pot moure els jobs a Cloud Run; mentre no hi sigui, el job no pot arribar a Neon i **falla** ([TECH_DEBT U3](../TECH_DEBT.md)) **[FET sobre el workflow; NO VERIFICAT l'estat del secret]**.

## Opció B — Manual en local
```bash
# amb DATABASE_URL_APP (Postgres local) i migracions aplicades (vegeu local-setup.md)
python manage.py process_yesterday_visits
```

Sortida esperada:
```
Visites d'ahir processades correctament
Visites processades: N
Refugis actualitzats: N
Total visitants afegits: N
Visites antigues purgades: N
```
(Només PostgreSQL: en local calen `DATABASE_URL_APP`, GDAL i les migracions aplicades.)

**Codi de sortida (D28)**: si el procés o la purga fallen, la comanda llança `CommandError` (missatge fix; la traça va al log) i surt amb **codi != 0**, de manera que el job de GitHub Actions queda en vermell. Abans imprimia l'error i sortia amb 0 **[FET]**.

## Notes
- Només processa **ahir**: si un dia falla, aquell dia no es reprocessa automàticament. Per recuperar-lo (en local, amb les variables de la BD que toqui): `python manage.py process_yesterday_visits --date 2026-12-09`. Admet qualsevol dia anterior a avui; avui, el futur o una data mal escrita donen `CommandError` i no s'escriu res. Les files de les visites es conserven 12 mesos, que és fins on es pot anar enrere **[FET]**.
- Compte en reprocessar un dia ja processat: si algú s'ha tret el refugi de «visitats» després, hi tornarà a sortir.
- Els visitats no es dupliquen a `user_visited_refuges` (`ON CONFLICT`: conserva el `created_at` original i el `visited_on` més recent); reexecutar el mateix dia és segur.
