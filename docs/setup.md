# Configuración de Masscer

Cuando las [herramientas](./installations.md) ya están, clona el proyecto, completa `.env` y levanta la aplicación. En Windows usa Git Bash.

## 1. Clonar

```bash
git clone https://github.com/Masscer-AI/Project.git
cd Project
```

## 2. Completar las herramientas del host

```bash
./install.sh
```

Si el script instaló uv o Node.js, cierra la terminal, abre otra y entra de nuevo a la carpeta del proyecto.

## 3. Variables de entorno

```bash
cp .env.example .env
```

## 4. PostgreSQL y PgBouncer

Docker tiene que estar en marcha.

```bash
./taskfile.sh postgres -u USUARIO -p CONTRASEÑA -d NOMBREDELABASE
```

El comando crea los dos contenedores e imprime las URLs. Pégalas en `.env`. Las dos usan el mismo valor: los contenedores reescriben `DB_CONNECTION_STRING` hacia PgBouncer, y los tests usan `DB_DIRECT_CONNECTION_STRING` directo a Postgres.

```bash
DB_CONNECTION_STRING=postgres://USUARIO:CONTRASEÑA@localhost:5432/NOMBREDELABASE
DB_DIRECT_CONNECTION_STRING=postgres://USUARIO:CONTRASEÑA@localhost:5432/NOMBREDELABASE
```

`LOGS_PASSWORD` ya viene en `.env.example`. `./taskfile.sh run` lo exige. Cámbialo si quieres otra clave para la pantalla de logs.

Para usar los modelos de OpenAI, reemplaza `OPENAI_API_KEY`. El resto de las claves del archivo se llenan cuando vas a usar esa función.

## 5. Arrancar

```bash
./taskfile.sh run
```

Ese comando instala las dependencias de Python y de npm, construye el frontend y levanta Django, el worker de Celery, Celery beat, FastAPI, Nginx, Redis, Chroma y Dozzle.

- Aplicación: `http://localhost` (el puerto es `NGINX_PORT` en `.env`; en el ejemplo es 80)
- Logs: `http://logs.localhost`
