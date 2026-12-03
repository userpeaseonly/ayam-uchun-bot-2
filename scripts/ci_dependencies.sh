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
  # Bound stalled mirror requests; the workflow also bounds this entire step.
  apt_options=(-o Acquire::Retries=3 -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30)
  sudo apt-get "${apt_options[@]}" update
  sudo apt-get "${apt_options[@]}" install -y --no-install-recommends "${packages[@]}"
else
  printf 'PDF and audio tools are already installed; skipping apt.\n'
fi

for tool in pdfinfo pdftotext pdftoppm ffmpeg ffprobe; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    printf '::error::Required CI tool is still missing: %s\n' "$tool" >&2
    exit 1
  fi
done
