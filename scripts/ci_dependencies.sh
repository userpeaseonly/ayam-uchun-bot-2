#!/usr/bin/env bash
set -euo pipefail

has_tools() {
  local tool
  for tool in "$@"; do
    command -v "$tool" >/dev/null 2>&1 || return 1
  done
}

packages=()
if ! has_tools pdfinfo pdftotext pdftoppm; then packages+=(poppler-utils); fi
if ! has_tools ffmpeg ffprobe; then packages+=(ffmpeg); fi

if ((${#packages[@]})); then
  codename="${CI_UBUNTU_CODENAME:-}"
  if [[ -z "$codename" ]]; then
    . /etc/os-release
    if [[ "$ID" != ubuntu ]]; then
      printf '::error::CI package setup requires Ubuntu.\n' >&2
      exit 1
    fi
    codename="$VERSION_CODENAME"
  fi
  if [[ ! "$codename" =~ ^[a-z][a-z0-9]+$ ]]; then
    printf '::error::Invalid Ubuntu release name.\n' >&2
    exit 1
  fi

  cache_dir="${CI_APT_CACHE_DIR:-${RUNNER_TEMP:-/tmp}/basirat-apt-archives}"
  mkdir -p "$cache_dir"
  sources_file=$(mktemp --suffix=.sources "${RUNNER_TEMP:-/tmp}/basirat-apt-XXXXXX")
  trap 'rm -f "$sources_file"' EXIT
  # Use official HTTPS mirrors for this invocation only, without changing the
  # runner's global sources or depending on its Azure mirror list.
  apt_options=(
    -o "Dir::Etc::sourcelist=$sources_file" -o Dir::Etc::sourceparts=-
    -o "Dir::Cache::archives=$cache_dir"
    -o APT::Keep-Downloaded-Packages=true
    -o APT::Update::Error-Mode=any -o Acquire::ForceIPv4=true
    -o Acquire::Retries=2 -o Acquire::http::Timeout=20 -o Acquire::https::Timeout=20
  )
  downloaded=false
  for mirror in archive.ubuntu.com us.archive.ubuntu.com; do
    printf 'Types: deb\nURIs: https://%s/ubuntu\nSuites: %s %s-updates\nComponents: main universe restricted multiverse\nSigned-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg\n\nTypes: deb\nURIs: https://security.ubuntu.com/ubuntu\nSuites: %s-security\nComponents: main universe restricted multiverse\nSigned-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg\n' \
      "$mirror" "$codename" "$codename" "$codename" > "$sources_file"
    printf 'Downloading CI packages using %s.\n' "$mirror"
    if timeout --signal=TERM --kill-after=5s 60s sudo apt-get "${apt_options[@]}" update \
      && timeout --signal=TERM --kill-after=5s 120s sudo apt-get "${apt_options[@]}" install -y --no-install-recommends --download-only "${packages[@]}"; then
      downloaded=true
      break
    fi
    printf '::warning::Package download failed through %s; trying the next official mirror if available.\n' "$mirror" >&2
  done
  if [[ "$downloaded" != true ]]; then
    printf '::error::CI package downloads failed through both official mirrors.\n' >&2
    exit 1
  fi
  # Only download operations are retried/timed out. Do not interrupt dpkg or
  # retry a partially applied installation when a network request stalls.
  sudo apt-get "${apt_options[@]}" install -y --no-install-recommends --no-download "${packages[@]}"
else
  printf 'PDF and audio tools are already installed; skipping apt.\n'
fi

for tool in pdfinfo pdftotext pdftoppm ffmpeg ffprobe; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    printf '::error::Required CI tool is still missing: %s\n' "$tool" >&2
    exit 1
  fi
done
