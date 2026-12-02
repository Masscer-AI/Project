#!/bin/bash
# Migrate script: runs Django management commands inside the Docker network.
# Usage:
#   ./migrate.sh                    - makemigrations + migrate
#   ./migrate.sh --check            - makemigrations + print unapplied plan (does not apply)
#   ./migrate.sh <app> <migration>  - revert to migration (e.g. ./migrate.sh ai_layers 0021)
#   ./migrate.sh <app> zero         - unapply all migrations for app

set -e

PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_ROOT"

# Load .env
if [[ -f .env ]]; then
    set -a; source .env; set +a
fi
export MSYS_NO_PATHCONV=1

if [[ -d "${PROJECT_ROOT}/server" ]]; then
    BACKEND_CONTEXT_PATH="${PROJECT_ROOT}/server"
else
    BACKEND_CONTEXT_PATH="${PROJECT_ROOT}"
fi

# Container / network config — must match run.sh defaults
DJANGO_IMAGE=${DJANGO_IMAGE:-masscer-django-img}
NETWORK_NAME=${NETWORK_NAME:-masscer-net}
PGBOUNCER_CONTAINER=${PGBOUNCER_CONTAINER:-pgbouncer_container}
REDIS_CONTAINER=${REDIS_CONTAINER:-redis-instance}
CHROMA_CONTAINER=${CHROMA_CONTAINER:-masscer-chroma}
CHROMA_MODEL_CACHE_VOLUME=${CHROMA_MODEL_CACHE_VOLUME:-masscer-chroma-model-cache}

if ! docker image inspect $DJANGO_IMAGE &>/dev/null; then
    echo "Django image '$DJANGO_IMAGE' not found. Run ./taskfile.sh run -r first."
    exit 1
fi

DB_URL_CONTAINER=$(grep "^DB_CONNECTION_STRING=" .env 2>/dev/null | cut -d= -f2- \
    | sed "s|localhost:[0-9]*|${PGBOUNCER_CONTAINER}:6432|g; \
           s|127\.0\.0\.1:[0-9]*|${PGBOUNCER_CONTAINER}:6432|g")
REDIS_INTERNAL="redis://${REDIS_CONTAINER}:6379"
CHROMA_HOST_CONTAINER=${CHROMA_HOST_CONTAINER:-$CHROMA_CONTAINER}
CHROMA_PORT_CONTAINER=${CHROMA_PORT_CONTAINER:-8000}

DJANGO_ENV=(
    --env-file .env
    -e DB_CONNECTION_STRING="$DB_URL_CONTAINER"
    -e CELERY_BROKER_URL="${REDIS_INTERNAL}/0"
    -e CELERY_RESULT_BACKEND=django-db
    -e REDIS_CACHE_URL="${REDIS_INTERNAL}/1"
    -e REDIS_NOTIFICATIONS_URL="${REDIS_INTERNAL}/2"
    -e MEDIA_ROOT=/app/storage
    -e CHROMA_HOST="$CHROMA_HOST_CONTAINER"
    -e CHROMA_PORT="$CHROMA_PORT_CONTAINER"
    -e CHROMA_PREWARM=0
    -e XDG_CACHE_HOME=/app/storage/.cache
)

run_manage() {
    docker run --rm \
        --network $NETWORK_NAME \
        "${DJANGO_ENV[@]}" \
        -v "${BACKEND_CONTEXT_PATH}:/app" \
        -v "./storage:/app/storage" \
        -v "${CHROMA_MODEL_CACHE_VOLUME}:/root/.cache/chroma" \
        $DJANGO_IMAGE python manage.py "$@"
}

if [ $# -eq 0 ]; then
    echo "Running makemigrations..."
    run_manage makemigrations
    bash "${PROJECT_ROOT}/scripts/fix_migrations.sh"
    echo "Running migrate..."
    run_manage migrate
elif [ "${1:-}" = "--check" ]; then
    echo "Generating migrations (will not apply)..."
    run_manage makemigrations
    bash "${PROJECT_ROOT}/scripts/fix_migrations.sh"
    echo "Unapplied plan (not applied):"
    run_manage migrate --plan
elif [ $# -eq 2 ]; then
    bash "${PROJECT_ROOT}/scripts/fix_migrations.sh"
    echo "Reverting $1 to migration $2..."
    run_manage migrate "$1" "$2"
else
    echo "Usage:"
    echo "  ./migrate.sh                    # makemigrations + migrate"
    echo "  ./migrate.sh --check            # makemigrations + plan, no apply"
    echo "  ./migrate.sh <app> <migration>  # revert (e.g. ./migrate.sh ai_layers 0021)"
    echo "  ./migrate.sh <app> zero         # unapply all for app"
    exit 1
fi

echo "Done."
