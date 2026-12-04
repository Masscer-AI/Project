Masscer AI Project

## Local development (current flow)

Host tools are Git, Docker, uv, Python 3.12, Node.js (20.19+ on the 20 line, or 22.12+), and npm. Details and the Windows, macOS, and Linux links are in [docs/installations.md](docs/installations.md). On Windows, run the commands below in Git Bash.

### 1) Install host tools

```bash
./install.sh
```

This checks the tools above. It installs uv, Python 3.12, and Node.js 22 when they are missing. Git and Docker keep their own installers, and the script prints the link. `./install.sh --check` only reports what is missing.

If it installed uv or Node.js, open a new terminal before continuing.

### 2) Configure environment

- Copy `.env.example` to `.env` and set your values.
- `./taskfile.sh run` requires `LOGS_PASSWORD` (already set in the example).

### 3) Ensure PostgreSQL + PgBouncer exist

Docker has to be running.

```bash
./taskfile.sh postgres -u <username> -p <password> -d <database_name>
```

Put both printed URLs in `.env` as `DB_CONNECTION_STRING` and `DB_DIRECT_CONNECTION_STRING`.

### 4) Start full local stack

```bash
./taskfile.sh run
```

`./taskfile.sh run` also installs the locked Python and npm packages.

This starts:
- Django
- Celery worker
- Celery beat
- FastAPI
- Nginx
- Dozzle (logs UI at `http://logs.localhost`)
- Redis
- Chroma

## Useful commands

```bash
# Rebuild backend + streaming images
./taskfile.sh run -r

# Skip host dependency install (uv/npm), useful for quick restarts
./taskfile.sh run -i

# Run frontend watch build
./taskfile.sh run -w

# Django migrations inside the Docker network
./taskfile.sh migrate --check   # generate + print plan, do not apply
./taskfile.sh migrate           # generate + apply after the plan looks safe

# Deploy to AWS from Pulumi directory (direnv-friendly)
cd pulumi && ./deploy.sh

# Skip bootstrap or migrations when needed
cd pulumi && ./deploy.sh --skip-bootstrap
cd pulumi && ./deploy.sh --skip-migrations

# Landing-only deploy (masscer.ai). Full ./deploy.sh also publishes the landing site.
cd pulumi && ./deploy-landing.sh

# Structure migration helper (backend to /server)
./taskfile.sh migrate_structure --dry-run
./taskfile.sh migrate_structure
```

## Default local URLs

Ports come from `.env`. The example file uses the values below.

- App (Nginx): `http://localhost` (`NGINX_PORT`, 80 in `.env.example`)
- Logs UI (Dozzle via Nginx): `http://logs.localhost` — set `LOGS_USERNAME` / `LOGS_PASSWORD` in `.env`
- Django (direct): `http://localhost:8001` (`DJANGO_PORT` in `.env.example`)
- FastAPI (direct): `http://localhost:8003` (`FASTAPI_PORT` in `.env.example`)
