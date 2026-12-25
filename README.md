<p align="center">
  <img src="docs/images/banner.webp" alt="Refugis Lliures API, with an example response for a hut" width="100%">
</p>

<p align="center">
  <a href="https://github.com/jordirev/RefugisLliures_Backend/actions/workflows/django.yml"><img src="https://github.com/jordirev/RefugisLliures_Backend/actions/workflows/django.yml/badge.svg?branch=main" alt="Test status"></a>
  <a href="https://github.com/jordirev/RefugisLliures_Backend/actions/workflows/docker.yml"><img src="https://github.com/jordirev/RefugisLliures_Backend/actions/workflows/docker.yml/badge.svg" alt="Docker image status"></a>
  <a href="https://codecov.io/github/jordirev/RefugisLliures_Backend"><img src="https://codecov.io/github/jordirev/RefugisLliures_Backend/graph/badge.svg?token=7PKLOQST3L" alt="Test coverage"></a>
  <img src="https://img.shields.io/badge/Python-3.14-1C3D32?logo=python&logoColor=white" alt="Python 3.14">
  <img src="https://img.shields.io/badge/Django-5.2%20LTS-197053?logo=django&logoColor=white" alt="Django 5.2 LTS">
  <img src="https://img.shields.io/badge/PostgreSQL-18%20%2B%20PostGIS-197053?logo=postgresql&logoColor=white" alt="PostgreSQL 18 with PostGIS">
  <a href="LICENCE"><img src="https://img.shields.io/badge/license-CC%20BY--NC--SA%204.0-4B5C56" alt="License: CC BY-NC-SA 4.0"></a>
</p>

<p align="center">
  <a href="https://refugislliures-api.onrender.com/redoc/">API reference</a> ·
  <a href="#run-it-locally">Run it locally</a> ·
  <a href="#what-it-does">Features</a> ·
  <a href="#how-it-is-built">Architecture</a> ·
  <a href="#tests">Tests</a> ·
  <a href="https://github.com/jordirev/RefugisLliures_Frontend">Mobile app</a>
</p>

This is the REST API behind **Refugis Lliures**, a mobile app for finding and looking after the unstaffed mountain huts of the Pyrenees. It serves a catalogue of 1,497 huts and handles everything the community adds to it: visits, reports, photos, questions, corrections and volunteer work days.

It is built with Django REST Framework on PostgreSQL. It began as a bachelor's thesis on Firestore and was later migrated to a relational database with row-level security.

## Explore the API

The reference is public, with 55 operations grouped by feature:

- [ReDoc](https://refugislliures-api.onrender.com/redoc/), best for reading
- [Swagger UI](https://refugislliures-api.onrender.com/swagger/), best for trying requests
- [OpenAPI file](https://refugislliures-api.onrender.com/swagger.json), for Postman or a client generator

The first visit can take a few seconds while the server wakes up. Searching huts needs no account:

```bash
curl "https://refugislliures-api.onrender.com/api/refuges/?name=armen"
```

Most other endpoints need a Firebase ID token in the `Authorization: Bearer <token>` header. To try them, run the API locally: it can issue test tokens.

## Run it locally

You do not need any account or API key. One command starts the API with test data, a local sign-in emulator and simulated file storage.

Install [Python 3.14](https://www.python.org/downloads/), [Docker](https://docs.docker.com/get-docker/), [Node.js](https://nodejs.org/) and GDAL. For GDAL, run `sudo apt install gdal-bin libgdal-dev` on Debian or Ubuntu, or use [OSGeo4W](https://trac.osgeo.org/osgeo4w/) on Windows.

### 1. Get the code

```bash
git clone https://github.com/jordirev/RefugisLliures_Backend.git
cd RefugisLliures_Backend
python -m venv .venv
```

Activate the environment with `source .venv/bin/activate` on macOS and Linux, or `.venv\Scripts\activate` on Windows. Then install the dependencies:

```bash
pip install -r requirements-e2e.txt
```

### 2. Start the database

```bash
docker run -d --name refugis-db -e POSTGRES_PASSWORD=postgres -p 5432:5432 postgis/postgis:18-3.6
```

Wait about ten seconds for it to start, then create the roles, the database and the extensions:

```bash
docker cp scripts/dev/setup_local_postgres.sh refugis-db:setup.sh
docker exec refugis-db bash setup.sh
```

### 3. Configure the project

Create the file `env/.env.development` with these lines. The passwords are the ones the script has just created, and only work on your machine.

```ini
USE_TEST_DATABASE=1
TEST_DATABASE_URL_APP=postgres://app:app_local_pw@localhost:5432/refugisdb_test
TEST_DATABASE_URL_MIGRATOR=postgres://migrator:migrator_local_pw@localhost:5432/refugisdb_test
```

Then set this variable in your terminal, so that the project uses the sign-in emulator instead of a real Firebase project.

macOS and Linux:

```bash
export FIREBASE_AUTH_EMULATOR_HOST=127.0.0.1:9099
```

Windows (PowerShell):

```powershell
$env:FIREBASE_AUTH_EMULATOR_HOST="127.0.0.1:9099"; $env:PYTHONUTF8=1
```

### 4. Create the tables and load the huts

```bash
python manage.py migrate --database=migrator
python manage.py load_refuges
```

### 5. Start the API

```bash
python manage.py e2e --serve
```

Swagger is now at <http://127.0.0.1:8020/swagger/>. Press `Ctrl+C` to stop: the test data is removed and the huts stay.

### 6. Make a request as a signed-in user

In a second terminal, activate the environment, set the variable from step 3 again and ask for a token. The test users include `anna`, `biel` and `admin`.

```bash
python manage.py dev_token anna
```

Send it with your request, or paste it in Swagger under **Authorize** as `Bearer <token>`:

```bash
curl http://127.0.0.1:8020/api/renovations/ -H "Authorization: Bearer <token>"
```

### Use your own services

To run the API with `python manage.py runserver` against real services, you need a PostgreSQL database such as Neon, a Firebase project and a Cloudflare R2 bucket. The [setup guide](docs/guides/local-setup.md) lists every variable.

## What it does

| Area | What the API covers |
|---|---|
| **Huts** | Search by name, type, condition, places and altitude. Descriptions in Catalan, Basque, Spanish, French and English, chosen from `Accept-Language` |
| **Visits** | Who plans to sleep where and when. A daily job turns past visits into each user's history |
| **Experiences** | Reports with photos and a condition rating, which updates the hut's average |
| **Questions** | Questions about a hut, with threaded answers |
| **Work days** | Volunteer repairs with participants and a private group link |
| **Proposals** | New huts, corrections and removals. Warns about possible duplicates and applies approved changes in one transaction |
| **Media** | Direct uploads to private storage, with processing before anything is published |
| **Moderation** | Reports, notices, user blocking, a blocklist of known images and an audit log |
| **Accounts** | Profile, avatar, saved huts and complete account deletion |

## How it is built

| Part | Technology |
|---|---|
| Framework | Django 5.2 LTS, Django REST Framework, Python 3.14 |
| Database | PostgreSQL with PostGIS, hosted on Neon |
| Sign-in | Firebase Authentication |
| Files | Cloudflare R2, through its S3 API |
| API reference | OpenAPI 2.0 with drf-yasg |
| Delivery | Docker, GitHub Actions, SonarCloud, Codecov, Render |

Each feature is a Django app with the same layers, so you always know where to look:

```mermaid
flowchart LR
  App[Mobile app] --> Auth[Token check] --> RLS[Database context<br>user and role] --> View
  View --> Selectors[Selectors<br>reads]
  View --> Services[Services<br>writes]
  Selectors --> DB[(PostgreSQL)]
  Services --> DB
  Services --> R2[(Cloudflare R2)]
```

```text
apps/
├── core/  auth/  health/              shared infrastructure
├── refuges/  accounts/                catalogue and users
├── visits/  experiences/  doubts/     community activity
├── renovations/  proposals/           work days and catalogue changes
└── uploads/  moderation/  audit/      media and safety
```

### Design decisions

- **The database enforces who can see what.** Every request sets the user and role for its transaction, and PostgreSQL row-level security filters the rows. A mistake in a view does not expose another user's private data. The API connects with a role that cannot change the schema.
- **Uploaded files are never trusted.** The phone uploads to a quarantine area through a signed URL. The API then checks the real file type, removes metadata such as GPS position, compresses the file and compares it with the blocklist. Only then is it published, under an unguessable name.
- **Errors can be traced without leaking details.** A server error returns a clear message and an `error_id`. The full trace is stored in the logs under the same id.
- **Deleting an account is all or nothing.** Rows and files are removed in one procedure, and if a file cannot be deleted nothing changes.

## Tests

There are more than 2,500 tests. The ones that need a database use a real PostgreSQL, with the same restricted role as in production.

| Command | What it runs |
|---|---|
| `pytest` | All unit and integration tests |
| `pytest apps/visits` | One feature |
| `python manage.py e2e` | Real HTTP requests against a running server, which cleans up after itself |

`pytest` needs an empty database, separate from the one with the huts. Create it in the same container:

```bash
docker exec -e TEST_DB_NAME=refugisdb_unit refugis-db bash setup.sh
```

The script prints two `export` lines. Paste them in your terminal and run `pytest`. In PowerShell, write each one as `$env:NAME="value"`. Without these variables, the tests that need a database are skipped.

GitHub Actions runs `pytest` on every pull request, and also builds the Docker image and checks that it starts and contains no secrets. See the [testing](docs/guides/testing.md) and [end-to-end](docs/guides/e2e.md) guides.

## Deployment

The [`Dockerfile`](Dockerfile) builds a production image for x86 and ARM that runs as an unprivileged user:

```bash
docker build -t refugis-lliures-api .
```

The [Docker guide](docs/integrations/docker.md) lists the variables it needs. Migrations are applied separately, with the database owner role.

## Documentation

The technical documentation is in Catalan. Start with the [index](docs/README.md), or go to:

- [Architecture](docs/ARCHITECTURE.md), with every route and its permissions
- [Database design](docs/design/postgres-schema.md) and [design decisions](docs/design/decisions.md)
- [User flows](docs/README.md#fluxos-dusuari-amb-diagrama-de-seqüència-mermaid), each with a sequence diagram
- [Known issues](docs/TECH_DEBT.md)

## License

[Creative Commons BY-NC-SA 4.0](LICENCE). You may share and adapt this project with attribution and under the same license. Commercial use is not allowed.

Created by [Jordi Reverter](https://github.com/jordirev).
