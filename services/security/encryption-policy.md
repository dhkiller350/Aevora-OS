# Aevora encryption policy

## At rest

- Release images should use LUKS2 for full-disk encryption, with recovery material handled outside the repository.
- SQLite databases are protected by disk encryption in the OS image. Sensitive values must not be stored in plaintext when a platform-specific encrypted store is available.
- Replit development data stays inside approved development folders and must not contain production secrets.

## In transit

- Local services bind to `127.0.0.1` by default.
- Any LAN-facing service must use TLS 1.3 where supported, disable plaintext administrative endpoints, and authenticate before exposing data.
- OpenSSL is used for certificate inspection and development certificate generation; production keys are never committed.

## Portable secrets and release integrity

- `age` or GnuPG may encrypt operator-held configuration backups.
- Package manifests carry SHA-256 checksums. The prototype App Center verifies them when a checksum is provided.
- ISO release artifacts must publish a detached checksum and, later, a maintainer signature.
- Never place passwords, API keys, private keys, recovery phrases, or tokens in source files, logs, package manifests, or screenshots.