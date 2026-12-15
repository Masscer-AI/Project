#!/usr/bin/env bash
# exit on error
set -o errexit

PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_ROOT"

# Prevent Git Bash from converting POSIX paths to Windows paths in Docker args
export MSYS_NO_PATHCONV=1

# Function to show usage
usage() {
    echo "Usage: $0 -u <username> -p <password> -d <database_name> [-e <postgres_port>]"
    echo "  -u  Username (required)"
    echo "  -p  Password (required)"
    echo "  -d  Database name (required)"
    echo "  -e  PostgreSQL port/endpoint (optional, default: 5432)"
    exit 1
}

# Default PostgreSQL port
PG_PORT=5432

# Parse arguments
while getopts ":u:p:d:e:" opt; do
    case $opt in
        u) USER="$OPTARG"
        ;;
        p) PASSWORD="$OPTARG"
        ;;
        d) DB_NAME="$OPTARG"
        ;;
        e) PG_PORT="$OPTARG"
        ;;
        \?) echo "Invalid option -$OPTARG" >&2
            usage
        ;;
    esac
done

# Check that required arguments are not empty
if [[ -z "$USER" || -z "$PASSWORD" || -z "$DB_NAME" ]]; then
    usage
fi

# Detect operating system
OS=$(uname | tr '[:upper:]' '[:lower:]')

# Function to adjust paths for Docker
adjust_path_for_docker() {
    local path="$1"
    if [[ "$OS" == "mingw"* || "$OS" == "cygwin"* || "$OS" == "windows"* ]]; then
        # Convert Unix-style path to Windows-style for Docker on Windows
        echo "/$(pwd | sed 's|^/c|c:|' | sed 's|/|\\|g')/$path"
    else
        # Use Unix-style path for Linux/MacOS
        echo "$(pwd)/$path"
    fi
}

# Check if PostgreSQL container already exists
CONTAINER_EXISTS=false
EXISTING_PORT=""
if docker ps -a --format '{{.Names}}' | grep -q "^postgres_container\$"; then
    CONTAINER_EXISTS=true
    # Check what port the existing container is using (works even if container is stopped)
    EXISTING_PORT=$(docker inspect postgres_container --format='{{(index (index .NetworkSettings.Ports "5432/tcp") 0).HostPort}}' 2>/dev/null || echo "")
fi

if [ "$CONTAINER_EXISTS" = true ] && [ "$EXISTING_PORT" = "$PG_PORT" ]; then
    echo "PostgreSQL container already exists on port $PG_PORT. Starting the container..."
    docker start postgres_container
elif [ "$CONTAINER_EXISTS" = true ] && [ "$EXISTING_PORT" != "$PG_PORT" ]; then
    echo "PostgreSQL container exists but on different port ($EXISTING_PORT). Recreating on port $PG_PORT..."
    # Stop and remove PgBouncer if it exists (it's linked to postgres_container)
    if docker ps -a --format '{{.Names}}' | grep -q "^pgbouncer_container\$"; then
        echo "Stopping and removing PgBouncer container (will be recreated)..."
        docker stop pgbouncer_container 2>/dev/null || true
        docker rm pgbouncer_container 2>/dev/null || true
    fi
    docker stop postgres_container 2>/dev/null || true
    docker rm postgres_container 2>/dev/null || true
    # Pull PostgreSQL image
    echo "Pulling PostgreSQL image..."
    docker pull postgres:latest

    # Create and run the PostgreSQL container
    echo "Creating and running PostgreSQL container on port $PG_PORT..."
    docker run -d \
        --name postgres_container \
        -e POSTGRES_DB="$DB_NAME" \
        -e POSTGRES_USER="$USER" \
        -e POSTGRES_PASSWORD="$PASSWORD" \
        -p "$PG_PORT:5432" \
        postgres:latest
else
    # Pull PostgreSQL image
    echo "Pulling PostgreSQL image..."
    docker pull postgres:latest

    # Create and run the PostgreSQL container
    echo "Creating and running PostgreSQL container on port $PG_PORT..."
    docker run -d \
        --name postgres_container \
        -e POSTGRES_DB="$DB_NAME" \
        -e POSTGRES_USER="$USER" \
        -e POSTGRES_PASSWORD="$PASSWORD" \
        -p "$PG_PORT:5432" \
        postgres:latest
fi

# Wait for PostgreSQL to be ready
echo "Waiting for PostgreSQL to initialize..."
sleep 10

# Create PgBouncer configuration files in the current directory (PWD)
echo "Creating PgBouncer configuration files..."
cat > "./pgbouncer.ini" <<EOF
[databases]
$DB_NAME = host=postgres_container port=5432 dbname=$DB_NAME user=$USER password=$PASSWORD

[pgbouncer]
listen_addr = 0.0.0.0
listen_port = 6432
auth_type = md5
auth_file = /etc/pgbouncer/userlist.txt
pool_mode = transaction
max_client_conn = 500
default_pool_size = 50
log_connections = 1
log_disconnections = 1
log_pooler_errors = 1
EOF

# Correctly generate userlist.txt for PgBouncer
echo "Generating userlist.txt..."
PASSWORD_HASH=$(echo -n "$PASSWORD$USER" | md5sum | awk '{print $1}')
cat > "./userlist.txt" <<EOF
"$USER" "md5$PASSWORD_HASH"
EOF

# Adjust paths for Docker
PGB_INI_PATH=$(adjust_path_for_docker "pgbouncer.ini")
USERLIST_PATH=$(adjust_path_for_docker "userlist.txt")

# Check if PgBouncer container already exists
if docker ps -a --format '{{.Names}}' | grep -q "^pgbouncer_container\$"; then
    echo "PgBouncer container already exists. Starting the container..."
    docker start pgbouncer_container
else
    # Pull PgBouncer image
    echo "Pulling PgBouncer image..."
    docker pull edoburu/pgbouncer:latest

    # Create and run the PgBouncer container
    echo "Creating and running PgBouncer container..."
    docker run -d \
        --name pgbouncer_container \
        --link postgres_container:postgres_container \
        -p 6432:6432 \
        -v "$PGB_INI_PATH:/etc/pgbouncer/pgbouncer.ini" \
        -v "$USERLIST_PATH:/etc/pgbouncer/userlist.txt" \
        -e DB_HOST=postgres_container \
        edoburu/pgbouncer:latest
fi

# Print connection strings
echo "PostgreSQL and PgBouncer are running."
echo "Add both to .env (see .env.example):"
echo "DB_CONNECTION_STRING=postgres://$USER:$PASSWORD@localhost:$PG_PORT/$DB_NAME"
echo "DB_DIRECT_CONNECTION_STRING=postgres://$USER:$PASSWORD@localhost:$PG_PORT/$DB_NAME"
echo "(App containers rewrite DB_CONNECTION_STRING → PgBouncer; tests use DB_DIRECT_CONNECTION_STRING → Postgres.)"
echo "PgBouncer URL (optional / reference): postgres://$USER:$PASSWORD@localhost:6432/$DB_NAME"
