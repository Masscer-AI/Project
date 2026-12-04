#!/usr/bin/env bash
# Host tools for local development. Lockfile packages are installed later by ./taskfile.sh run.

if [[ -z "${BASH_VERSION:-}" ]]; then
  printf '%s\n' "Run this script with bash: bash ./install.sh"
  exit 1
fi

set -euo pipefail

# Git Bash rewrites arguments that look like Unix paths when it calls Windows programs.
export MSYS_NO_PATHCONV=1

# Vite 7 accepts Node 20.19+ or 22.12+. The 22 line is what we install when Node is missing or older.
NODE_SERIES="latest-v22.x"
NODE_REQUIREMENT="Node.js 20.19+ or 22.12+"

UV_DOCS="https://docs.astral.sh/uv/getting-started/installation/"
NODE_DOCS="https://nodejs.org/en/download"
GIT_WIN="https://git-scm.com/download/win"
GIT_MAC="https://git-scm.com/download/mac"
GIT_LINUX="https://git-scm.com/download/linux"
WSL_DOCS="https://learn.microsoft.com/en-us/windows/wsl/install"
DOCKER_DESKTOP_WIN="https://docs.docker.com/desktop/setup/install/windows-install/"
DOCKER_DESKTOP_MAC="https://docs.docker.com/desktop/setup/install/mac-install/"
DOCKER_ENGINE="https://docs.docker.com/engine/install/"
DOCKER_WSL="https://docs.docker.com/desktop/wsl/"
DOCKER_POSTINSTALL="https://docs.docker.com/engine/install/linux-postinstall/"

if [[ -t 1 ]]; then
  RED=$'\033[31m'
  GREEN=$'\033[32m'
  YELLOW=$'\033[33m'
  BLUE=$'\033[34m'
  BOLD=$'\033[1m'
  RESET=$'\033[0m'
else
  RED=""
  GREEN=""
  YELLOW=""
  BLUE=""
  BOLD=""
  RESET=""
fi

info() { printf '%s%s%s\n' "$BLUE" "$*" "$RESET"; }
success() { printf '%s%s%s\n' "$GREEN" "$*" "$RESET"; }
warn() { printf '%s%s%s\n' "$YELLOW" "$*" "$RESET"; }
error() { printf '%s%s%s\n' "$RED" "$*" "$RESET"; }

have() { command -v "$1" >/dev/null 2>&1; }

os_kind() {
  local uname_s
  uname_s="$(uname -s)"
  case "$uname_s" in
    Darwin) printf '%s\n' "mac" ;;
    Linux)
      if [[ -n "${WSL_DISTRO_NAME:-}" ]] || grep -qi microsoft /proc/version 2>/dev/null; then
        printf '%s\n' "wsl"
      else
        printf '%s\n' "linux"
      fi
      ;;
    MINGW*|MSYS*|CYGWIN*) printf '%s\n' "windows" ;;
    *) printf '%s\n' "other" ;;
  esac
}

OS="$(os_kind)"
UNAME="$(uname -s)"

CHECK_ONLY=0
PATH_UPDATED=0
READY=1
ROWS=""
NOTES=""
RC_FILE=""
WORK=""

cleanup() {
  if [[ -n "${WORK:-}" && -d "$WORK" ]]; then
    rm -rf "$WORK" || true
  fi
}

usage() {
  cat <<EOF
Usage: ./install.sh [--check]

Checks the host tools used by ./taskfile.sh run.
Installs uv, Python 3.12, and Node.js 22 when they are missing.
Prints links for Git and Docker, which need their own installers.

  --check   Report what is missing and do not install anything.
  --help    Show this help.
EOF
}

add_note() {
  NOTES="${NOTES}$1"$'\n\n'
}

row() {
  local name="$1" status="$2" detail="$3"
  ROWS="${ROWS}${name}"$'\x1f'"${status}"$'\x1f'"${detail}"$'\n'
  case "$status" in
    ok|installed) ;;
    *) READY=0 ;;
  esac
}

one_line() {
  local text="$1"
  text="${text%%$'\r'*}"
  printf '%s' "${text%%$'\n'*}"
}

add_user_bins() {
  case "$OS" in
    windows) export PATH="$HOME/.local/node:$HOME/.local/bin:$PATH" ;;
    *) export PATH="$HOME/.local/node/bin:$HOME/.local/bin:$PATH" ;;
  esac
  hash -r 2>/dev/null || true
}

shell_rc_file() {
  local shell_name
  shell_name="$(basename "${SHELL:-}")"
  case "$OS" in
    mac)
      if [[ "$shell_name" == "bash" ]]; then
        printf '%s\n' "$HOME/.bash_profile"
      else
        printf '%s\n' "$HOME/.zshrc"
      fi
      ;;
    *)
      if [[ "$shell_name" == "zsh" ]]; then
        printf '%s\n' "$HOME/.zshrc"
      else
        printf '%s\n' "$HOME/.bashrc"
      fi
      ;;
  esac
}

windows_path_script() {
  cat <<'EOF'
param(
  [Parameter(Mandatory = $true)][string]$Bin,
  [Parameter(Mandatory = $true)][string]$NodeDir
)
$userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
if ([string]::IsNullOrEmpty($userPath)) { $userPath = '' }
foreach ($dir in @($Bin, $NodeDir)) {
  $pattern = '(?i)(^|;)' + [Regex]::Escape($dir) + '(;|$)'
  if ($userPath -notmatch $pattern) {
    if ($userPath -eq '') { $userPath = $dir } else { $userPath = "$dir;$userPath" }
  }
}
[Environment]::SetEnvironmentVariable('Path', $userPath, 'User')
EOF
}

update_windows_user_path() {
  local ps1 bin_win node_win ps1_win status
  have powershell.exe || return 1
  have cygpath || return 1
  ps1="$(mktemp "${TMPDIR:-/tmp}/masscer-path.XXXXXX")"
  bin_win="$(cygpath -w "$HOME/.local/bin")"
  node_win="$(cygpath -w "$HOME/.local/node")"
  ps1_win="$(cygpath -w "$ps1")"
  windows_path_script > "$ps1"
  status=0
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$ps1_win" -Bin "$bin_win" -NodeDir "$node_win" || status=$?
  rm -f "$ps1"
  return "$status"
}

remember_path() {
  local rc path_line rc_ok=0
  case "$OS" in
    windows) path_line='export PATH="$HOME/.local/node:$HOME/.local/bin:$PATH"' ;;
    *) path_line='export PATH="$HOME/.local/node/bin:$HOME/.local/bin:$PATH"' ;;
  esac
  rc="$(shell_rc_file)"
  RC_FILE="$rc"
  if [[ -f "$rc" ]] && grep -q ">>> masscer host tools >>>" "$rc"; then
    rc_ok=1
  elif {
    printf '\n# >>> masscer host tools >>>\n'
    printf '%s\n' "$path_line"
    printf '# <<< masscer host tools <<<\n'
  } >> "$rc"; then
    rc_ok=1
  else
    add_note "Could not update ${rc}. Add this line to that file: ${path_line}"
  fi
  if [[ "$OS" == "windows" ]]; then
    if update_windows_user_path; then
      rc_ok=1
    else
      add_note "Git Bash will pick up the tools from ${rc}. Windows did not update the user Path. Add %USERPROFILE%\\.local\\bin and %USERPROFILE%\\.local\\node in the user environment variables. ${UV_DOCS}"
    fi
  fi
  if [[ "$rc_ok" -eq 1 ]]; then
    PATH_UPDATED=1
  fi
}

node_version_ok() {
  local raw="$1" major minor rest
  raw="${raw%%$'\r'*}"
  raw="${raw#v}"
  major="${raw%%.*}"
  rest="${raw#*.}"
  minor="${rest%%.*}"
  [[ "$major" =~ ^[0-9]+$ && "$minor" =~ ^[0-9]+$ ]] || return 1
  if [[ "$major" -eq 20 && "$minor" -ge 19 ]]; then
    return 0
  fi
  if [[ "$major" -gt 22 ]]; then
    return 0
  fi
  if [[ "$major" -eq 22 && "$minor" -ge 12 ]]; then
    return 0
  fi
  return 1
}

node_satisfies() {
  local raw
  raw="$(node -v 2>/dev/null || true)"
  [[ -n "$raw" ]] || return 1
  node_version_ok "$raw"
}

sha256_file() {
  if have sha256sum; then
    sha256sum "$1" | awk '{print $1}'
    return 0
  fi
  if have shasum; then
    shasum -a 256 "$1" | awk '{print $1}'
    return 0
  fi
  return 1
}

node_asset_suffix() {
  local arch
  case "$(uname -m)" in
    x86_64|amd64) arch="x64" ;;
    aarch64|arm64) arch="arm64" ;;
    *) return 1 ;;
  esac
  case "$OS" in
    linux|wsl) printf '%s\n' "linux-${arch}.tar.gz" ;;
    mac) printf '%s\n' "darwin-${arch}.tar.gz" ;;
    windows) printf '%s\n' "win-${arch}.zip" ;;
    *) return 1 ;;
  esac
}

install_node_tree() {
  local suffix sums asset_name expected actual archive url top_name staging node_bin
  suffix="$(node_asset_suffix)" || return 1
  have curl || return 1
  have tar || return 1
  have awk || return 1
  WORK="$(mktemp -d "${TMPDIR:-/tmp}/masscer-node.XXXXXX")"
  sums="$WORK/SHASUMS256.txt"
  info "Downloading the Node.js 22 file list..."
  curl -fsSL --retry 3 --retry-delay 2 -o "$sums" "https://nodejs.org/dist/${NODE_SERIES}/SHASUMS256.txt" || return 1
  asset_name="$(awk -v suffix="$suffix" '
    $2 ~ /^node-v/ {
      ending = "-" suffix
      if (length($2) >= length(ending) && substr($2, length($2) - length(ending) + 1) == ending) {
        print $2
        exit
      }
    }
  ' "$sums")"
  [[ -n "$asset_name" ]] || return 1
  expected="$(awk -v name="$asset_name" '$2 == name { print $1; exit }' "$sums")"
  [[ -n "$expected" ]] || return 1
  archive="$WORK/$asset_name"
  url="https://nodejs.org/dist/${NODE_SERIES}/${asset_name}"
  info "Downloading ${asset_name}..."
  curl -fL --retry 3 --retry-delay 2 -o "$archive" "$url" || return 1
  actual="$(sha256_file "$archive")" || return 1
  if [[ "$actual" != "$expected" ]]; then
    error "Checksum did not match for ${asset_name}."
    return 1
  fi
  tar -xf "$archive" -C "$WORK" || return 1
  top_name="${asset_name%.tar.gz}"
  top_name="${top_name%.zip}"
  [[ -d "$WORK/$top_name" ]] || return 1
  mkdir -p "$HOME/.local" || return 1
  staging="$HOME/.local/node.new"
  rm -rf "$staging"
  mv "$WORK/$top_name" "$staging" || return 1
  if [[ -e "$HOME/.local/node" ]] && ! rm -rf "$HOME/.local/node"; then
    rm -rf "$staging" || true
    error "Could not replace $HOME/.local/node. Close programs using that Node.js and run ./install.sh again."
    return 1
  fi
  mv "$staging" "$HOME/.local/node" || return 1
  if [[ "$OS" == "windows" ]]; then
    chmod +x "$HOME/.local/node/npm" "$HOME/.local/node/npx" 2>/dev/null || true
    node_bin="$HOME/.local/node/node.exe"
  else
    chmod +x "$HOME/.local/node/bin/node" "$HOME/.local/node/bin/npm" "$HOME/.local/node/bin/npx" || true
    node_bin="$HOME/.local/node/bin/node"
  fi
  [[ -f "$node_bin" ]] || return 1
  "$node_bin" -v >/dev/null || return 1
}

git_install_note() {
  case "$OS" in
    windows)
      printf 'Install Git for Windows. It includes Git Bash, which is the shell this script runs in.\n%s\n' "$GIT_WIN"
      ;;
    mac)
      printf 'Install Git. From a terminal: xcode-select --install\n%s\n' "$GIT_MAC"
      ;;
    *)
      printf 'Install Git with your package manager. On Debian/Ubuntu: sudo apt-get update && sudo apt-get install -y git\n%s\n' "$GIT_LINUX"
      ;;
  esac
}

docker_install_note() {
  case "$OS" in
    windows)
      cat <<EOF
Docker Desktop has its own installer and needs WSL2, so this script cannot install it.
  1. Open PowerShell as administrator and run: wsl --install
     ${WSL_DOCS}
  2. Restart the computer.
  3. Install Docker Desktop: ${DOCKER_DESKTOP_WIN}
  4. Open Docker Desktop and wait until it is running.
  5. Run ./install.sh again.
EOF
      ;;
    mac)
      cat <<EOF
Install Docker Desktop, open it, and wait until it is running.
${DOCKER_DESKTOP_MAC}
Then run ./install.sh again.
EOF
      ;;
    wsl)
      cat <<EOF
Install Docker Desktop on Windows and turn on WSL integration: ${DOCKER_WSL}
Or install Docker Engine inside this distro: ${DOCKER_ENGINE}
Then run ./install.sh again.
EOF
      ;;
    linux)
      cat <<EOF
Install Docker Engine for your distribution: ${DOCKER_ENGINE}
Start it with: sudo systemctl enable --now docker
Then run ./install.sh again.
EOF
      ;;
    *)
      cat <<EOF
Install Docker, start it, and run ./install.sh again.
${DOCKER_ENGINE}
EOF
      ;;
  esac
}

docker_stopped_note() {
  case "$OS" in
    windows|mac)
      printf '%s\n' "Docker is installed, but the engine is not running. Open Docker Desktop and wait until it is running, then run ./install.sh again."
      ;;
    *)
      printf '%s\n%s\n' "Docker is installed, but the engine is not running. Start it with: sudo systemctl start docker" "$DOCKER_ENGINE"
      ;;
  esac
}

check_git() {
  if have git; then
    row "Git" "ok" "$(one_line "$(git --version 2>/dev/null || true)")"
    return
  fi
  row "Git" "missing" "not installed"
  add_note "$(git_install_note)"
}

check_docker() {
  local err
  if ! have docker; then
    row "Docker" "missing" "not installed"
    add_note "$(docker_install_note)"
    return
  fi
  if docker info >/dev/null 2>&1; then
    row "Docker" "ok" "$(one_line "$(docker --version 2>/dev/null || true)")"
    return
  fi
  err="$(docker info 2>&1 || true)"
  if printf '%s' "$err" | grep -qi 'permission denied'; then
    row "Docker" "stopped" "engine is up, this user cannot access it"
    add_note "This user cannot talk to the Docker engine. On Linux, add the user to the docker group and open a new terminal. ${DOCKER_POSTINSTALL}"
    return
  fi
  row "Docker" "stopped" "installed, engine is not running"
  add_note "$(docker_stopped_note)"
}

ensure_uv() {
  local install_status
  add_user_bins
  if have uv; then
    row "uv" "ok" "$(one_line "$(uv --version 2>/dev/null || true)")"
    return
  fi
  if [[ "$CHECK_ONLY" -eq 1 ]]; then
    row "uv" "missing" "$UV_DOCS"
    return
  fi
  case "$OS" in
    linux|wsl|mac)
      have curl || {
        row "uv" "missing" "curl is required to download uv"
        add_note "Install curl and run ./install.sh again. On Debian/Ubuntu: sudo apt-get update && sudo apt-get install -y curl ca-certificates"
        return
      }
      info "Installing uv..."
      install_status=0
      curl -LsSf https://astral.sh/uv/install.sh | sh || install_status=$?
      ;;
    windows)
      have powershell.exe || {
        row "uv" "missing" "$UV_DOCS"
        return
      }
      info "Installing uv..."
      install_status=0
      powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex" || install_status=$?
      ;;
    *)
      row "uv" "missing" "$UV_DOCS"
      add_note "Install uv from ${UV_DOCS}"
      return
      ;;
  esac
  add_user_bins
  if have uv; then
    remember_path
    row "uv" "installed" "$(one_line "$(uv --version 2>/dev/null || true)")"
    return
  fi
  row "uv" "failed" "installer exited ${install_status}. ${UV_DOCS}"
}

ensure_python() {
  local py
  if ! have uv; then
    row "Python" "missing" "uv installs Python 3.12"
    return
  fi
  if py="$(uv python find 3.12 2>/dev/null)"; then
    row "Python" "ok" "$(one_line "$py")"
    return
  fi
  if [[ "$CHECK_ONLY" -eq 1 ]]; then
    row "Python" "missing" "uv python install 3.12"
    return
  fi
  info "Installing Python 3.12..."
  if ! uv python install 3.12; then
    row "Python" "failed" "uv python install 3.12 failed"
    return
  fi
  if py="$(uv python find 3.12 2>/dev/null)"; then
    row "Python" "installed" "$(one_line "$py")"
    return
  fi
  row "Python" "failed" "uv installed Python 3.12, but uv python find 3.12 did not see it"
}

node_missing_detail() {
  local current="$1"
  if [[ -n "$current" ]]; then
    printf 'found %s; Vite 7 needs %s' "$(one_line "$current")" "$NODE_REQUIREMENT"
  else
    printf 'Vite 7 needs %s. %s' "$NODE_REQUIREMENT" "$NODE_DOCS"
  fi
}

ensure_node() {
  local current=""
  add_user_bins
  if node_satisfies && have npm; then
    row "Node.js" "ok" "$(one_line "$(node -v 2>/dev/null || true)")"
    row "npm" "ok" "$(one_line "$(npm -v 2>/dev/null || true)")"
    return
  fi
  if have node; then
    current="$(node -v 2>/dev/null || true)"
  fi
  if [[ "$CHECK_ONLY" -eq 1 ]]; then
    row "Node.js" "missing" "$(node_missing_detail "$current")"
    if have npm; then
      row "npm" "ok" "$(one_line "$(npm -v 2>/dev/null || true)")"
    else
      row "npm" "missing" "included with Node.js"
    fi
    return
  fi
  case "$OS" in
    linux|wsl|mac|windows) ;;
    *)
      row "Node.js" "missing" "$(node_missing_detail "$current")"
      row "npm" "missing" "included with Node.js"
      add_note "Install ${NODE_REQUIREMENT} from ${NODE_DOCS}"
      return
      ;;
  esac
  if ! have curl || ! have tar || ! have awk || ! { have sha256sum || have shasum; }; then
    row "Node.js" "missing" "$(node_missing_detail "$current")"
    row "npm" "missing" "included with Node.js"
    add_note "Installing Node.js needs curl, tar, awk, and sha256sum (or shasum). Install those, then run ./install.sh again. ${NODE_DOCS}"
    return
  fi
  if ! node_asset_suffix >/dev/null; then
    row "Node.js" "missing" "no Node.js build for $(uname -m)"
    row "npm" "missing" "included with Node.js"
    add_note "Install ${NODE_REQUIREMENT} from ${NODE_DOCS}"
    return
  fi
  info "Installing Node.js 22 into $HOME/.local/node ..."
  if ! install_node_tree; then
    row "Node.js" "failed" "download or extract failed. ${NODE_DOCS}"
    row "npm" "failed" "included with Node.js"
    return
  fi
  add_user_bins
  remember_path
  if node_satisfies && have npm; then
    row "Node.js" "installed" "$(one_line "$(node -v 2>/dev/null || true)") in ~/.local/node"
    row "npm" "installed" "$(one_line "$(npm -v 2>/dev/null || true)")"
    return
  fi
  row "Node.js" "failed" "files are in ~/.local/node, but node on PATH is still $(one_line "$(command -v node 2>/dev/null || true)")"
  row "npm" "failed" "included with Node.js"
  add_note "Open a new terminal so ~/.local/node is first on PATH, then run ./install.sh again."
}

print_report() {
  local name status detail color padded
  printf '\n%sHost tools%s\n\n' "$BOLD" "$RESET"
  printf '  %-12s %-12s %s\n' "Tool" "Status" "Detail"
  while IFS=$'\x1f' read -r name status detail; do
    [[ -n "$name" ]] || continue
    case "$status" in
      ok|installed) color="$GREEN" ;;
      stopped) color="$YELLOW" ;;
      *) color="$RED" ;;
    esac
    padded="$(printf '%-12s' "$status")"
    printf '  %-12s %s%s%s %s\n' "$name" "$color" "$padded" "$RESET" "$detail"
  done < <(printf '%s' "$ROWS")
  printf '\n'
}

print_followup() {
  if [[ -n "$NOTES" ]]; then
    printf '%s\n' "$NOTES"
  fi
  printf '%s\n' "Pandoc is already installed in the Django image. Document export is Word (.docx). MiKTeX and FFmpeg are outside this setup."
  printf '\n'
  if [[ "$READY" -eq 1 && "$PATH_UPDATED" -eq 1 ]]; then
    if [[ -n "$RC_FILE" ]]; then
      success "Shell profile updated: ${RC_FILE}"
    fi
    success "Close this terminal and open a new one before the next command."
    printf '\n'
  fi
  if [[ "$READY" -eq 1 ]]; then
    success "All required host tools are ready."
    cat <<EOF

Next:
  1. Copy .env.example to .env and set the values.
  2. ./taskfile.sh postgres -u <user> -p <password> -d <database>
  3. ./taskfile.sh run

./taskfile.sh run installs the Python and npm packages from the lockfiles.
EOF
    return
  fi
  error "Some required tools are still missing. Fix the items above, then run ./install.sh again."
}

main() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --check) CHECK_ONLY=1 ;;
      -h|--help) usage; exit 0 ;;
      *)
        error "Unknown option: $1"
        usage
        exit 1
        ;;
    esac
    shift
  done

  case "$OS" in
    windows) info "Detected Windows." ;;
    wsl) info "Detected WSL." ;;
    mac) info "Detected macOS." ;;
    linux) info "Detected Linux." ;;
    *) info "Detected ${UNAME}. This script can check tools here and will print links instead of installing." ;;
  esac
  if [[ "$CHECK_ONLY" -eq 1 ]]; then
    info "Check only. Nothing will be installed."
  fi

  add_user_bins
  check_git
  check_docker
  ensure_uv
  ensure_python
  ensure_node
  print_report
  print_followup

  if [[ "$READY" -eq 1 ]]; then
    exit 0
  fi
  exit 1
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
  trap cleanup EXIT
  main "$@"
fi
