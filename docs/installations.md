# Instalación de herramientas

Masscer corre en Docker. En la computadora solo hacen falta estas herramientas:

- Git
- Docker
- uv
- Python 3.12
- Node.js 20.19 o posterior dentro de la serie 20, o Node.js 22.12 o posterior
- npm

`./install.sh` las revisa. Instala uv, Python 3.12 y Node.js 22 cuando faltan. Git y Docker usan su propio instalador: el script muestra el enlace y los pasos.

En Windows, ejecútalo en Git Bash, la terminal que instala Git for Windows. No lo ejecutes en el Símbolo del sistema ni en PowerShell.

```bash
./install.sh          # revisa e instala lo que puede
./install.sh --check  # solo revisa, no instala nada
```

Si instaló uv o Node.js, cierra esa terminal y abre otra antes de seguir. La configuración del proyecto está en [setup.md](./setup.md).

## Git y Docker, a mano

Git hace falta para clonar el repositorio, así que va antes de `./install.sh`.

- Windows: [Git for Windows](https://git-scm.com/download/win)
- macOS: [Git](https://git-scm.com/download/mac), o `xcode-select --install`
- Linux: [Git](https://git-scm.com/download/linux)

Docker tiene que estar instalado y en marcha. El script no lo instala.

- Windows: [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/). Pide WSL2. En una PowerShell de administrador: `wsl --install`. Reinicia, instala Docker Desktop, ábrelo y espera a que diga que está corriendo. Guía de WSL: [Instalar WSL](https://learn.microsoft.com/en-us/windows/wsl/install).
- macOS: [Docker Desktop](https://docs.docker.com/desktop/setup/install/mac-install/). Ábrelo y espera a que esté corriendo.
- Linux: [Docker Engine](https://docs.docker.com/engine/install/).

## uv, Python y Node.js

Dentro del repositorio:

```bash
./install.sh
```

- uv instala y usa Python 3.12. No hace falta pyenv ni el instalador de python.org.
- Node.js 22 queda en `~/.local/node` si la versión actual no le sirve a Vite 7. npm viene con Node.js.

## Qué no se instala

Estas herramientas ya no forman parte de la preparación de la máquina:

- pyenv
- Ollama
- Visual C++ Build Tools
- Pandoc. Ya está en la imagen de Django. La exportación de documentos es Word (`.docx`).
- MiKTeX
- FFmpeg

Un editor, por ejemplo VS Code, es opcional.

Cuando `./install.sh` marque todo como listo, sigue con la [configuración](./setup.md).
