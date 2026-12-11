# Aevora OS security baseline

Aevora uses defense in depth. The baseline is designed for the future Debian/Ubuntu image and is not applied automatically in Replit.

## Five layers

1. **Network boundary** — nftables with default-deny inbound traffic, loopback and established-connection rules, explicit service allowlists, and rate limits.
2. **Service boundary** — systemd least privilege, private temporary directories, restricted writable paths, and localhost-first service binding.
3. **Abuse protection** — Fail2ban for SSH and future authenticated services, with escalating bans and a recidive jail.
4. **Process boundary** — AppArmor profiles, seccomp/systemd sandboxing, auditd rules, read-only roots where possible, and no ambient capabilities.
5. **Data boundary** — LUKS2 full-disk encryption, TLS for network services, age/GnuPG for portable secrets, SHA-256 package checksums, and a no-secrets-in-source policy.

The configuration files in this directory are reviewable inputs. `scripts/security-audit.sh` checks their presence and local tool availability. `scripts/setup-security-tools.sh --apply` is the explicit, privileged installation path for a Debian/Ubuntu host.