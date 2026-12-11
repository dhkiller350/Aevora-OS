#!/usr/bin/env bash
set -Eeuo pipefail

# Gzip stores modification time in an unsigned 32-bit field. Use a stable,
# valid date when a source ZIP has no Git metadata instead of emitting an
# ambiguous zero timestamp or an invalid value from the caller's environment.
DEFAULT_ARCHIVE_EPOCH=946684800
MAX_GZIP_EPOCH=4294967295
epoch="${SOURCE_DATE_EPOCH:-}"

if [[ -z "$epoch" ]] && command -v git >/dev/null 2>&1; then
  epoch="$(git log -1 --format=%ct 2>/dev/null || true)"
fi
if [[ -z "$epoch" ]]; then
  epoch="$DEFAULT_ARCHIVE_EPOCH"
fi

if [[ ! "$epoch" =~ ^[0-9]{1,10}$ ]]; then
  printf '[source-date-epoch] ERROR: SOURCE_DATE_EPOCH must be a non-negative Unix timestamp.\n' >&2
  exit 1
fi

normalized=$((10#$epoch))
if ((normalized > MAX_GZIP_EPOCH)); then
  printf "[source-date-epoch] ERROR: SOURCE_DATE_EPOCH exceeds gzip's 32-bit timestamp limit (%s).\n" \
    "$MAX_GZIP_EPOCH" >&2
  exit 1
fi

printf '%s\n' "$normalized"
