#!/usr/bin/env bash
set -u

DEFAULTS_FILE="${AEVORA_DEFAULTS_FILE:-/etc/default/aevora}"
if [[ -r "$DEFAULTS_FILE" ]]; then
  # shellcheck disable=SC1090
  source "$DEFAULTS_FILE"
fi

if [[ "${AEVORA_BOOT_AUDIO_ENABLED:-1}" != "1" ]]; then
  exit 0
fi

audio_file="${AEVORA_BOOT_AUDIO_FILE:-/opt/aevora/branding/aevora-boot-menu.ogg}"
if [[ ! -r "$audio_file" ]]; then
  printf '[aevora-boot-audio] Startup cue is unavailable: %s\n' "$audio_file" >&2
  exit 0
fi

if ! command -v paplay >/dev/null 2>&1; then
  printf '[aevora-boot-audio] paplay is unavailable; continuing boot without audio.\n' >&2
  exit 0
fi

# XFCE autostart provides the active desktop audio session. Retry briefly while
# PipeWire/PulseAudio finishes creating its socket, but never delay boot.
for _attempt in {1..8}; do
  if paplay --client-name=AevoraBoot --property=media.role=event "$audio_file" >/dev/null 2>&1; then
    exit 0
  fi
  sleep 0.5
done

printf '[aevora-boot-audio] Audio session was not ready; continuing without the cue.\n' >&2
exit 0