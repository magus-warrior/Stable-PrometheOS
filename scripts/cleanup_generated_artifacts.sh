#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

DRY_RUN=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    *)
      echo "Unknown option: $arg" >&2
      echo "Usage: $0 [--dry-run]" >&2
      exit 2
      ;;
  esac
done

TARGETS=(
  ".venv"
  "piper"
  "whisper.cpp"
  "bin/whisper"
  "vosk-model.zip"
  "logs/install_*.log"
  "homeauto.db"
  "homeauto.db-shm"
  "homeauto.db-wal"
  "homeauto/homeauto.db"
  "homeauto/homeauto.db-shm"
  "homeauto/homeauto.db-wal"
  "static/uploads/messages"
  "install_status.json"
)

echo "Cleaning generated HomeAuto artifacts from: $ROOT_DIR"
[ "$DRY_RUN" -eq 1 ] && echo "Dry-run mode enabled; no files will be removed."

for pattern in "${TARGETS[@]}"; do
  shopt -s nullglob
  matches=( $pattern )
  shopt -u nullglob

  if [ ${#matches[@]} -eq 0 ]; then
    continue
  fi

  for path in "${matches[@]}"; do
    if [ "$DRY_RUN" -eq 1 ]; then
      echo "[DRY-RUN] rm -rf -- $path"
    else
      echo "rm -rf -- $path"
      rm -rf -- "$path"
    fi
  done
done

echo "Done."
