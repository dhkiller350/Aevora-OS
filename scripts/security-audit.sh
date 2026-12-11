#!/usr/bin/env bash
set -Eeuo pipefail

trap 'printf "\n[security-audit] ERROR at line %s\n" "$LINENO" >&2' ERR
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
failures=0

check_command() {
  if command -v "$1" >/dev/null 2>&1; then
    printf '[ok] %s\n' "$1"
  else
    printf '[missing] %s\n' "$1"
    failures=$((failures + 1))
  fi
}

for file in \
  "$ROOT/services/security/nftables.conf" \
  "$ROOT/services/security/fail2ban/aevora.local" \
  "$ROOT/services/security/aevora-audit.rules" \
  "$ROOT/services/security/encryption-policy.md"; do
  if [[ -f "$file" ]]; then
    printf '[ok] %s\n' "${file#"$ROOT"/}"
  else
    printf '[missing] %s\n' "${file#"$ROOT"/}"
    failures=$((failures + 1))
  fi
done

for tool in nft fail2ban-client aa-status auditctl cryptsetup openssl gpg; do
  check_command "$tool"
done

if ((failures)); then
  printf '[security-audit] %s check(s) need attention. This audit does not change the host.\n' "$failures" >&2
  exit 1
fi
printf '[security-audit] Security baseline files and tools are present.\n'