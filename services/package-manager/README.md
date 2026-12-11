# Aevora App Center package manager

The approved catalog maps stable application IDs to fixed Debian package names.
Browser clients never submit package names or APT arguments.

Inside Aevora OS, the package API runs as the locked, dedicated
`aevora-packages` system account. PolicyKit allows only this account to run the
fixed `/usr/local/libexec/aevora-package-helper` command; the root-owned
catalog and its parent directories must not be writable by other users.
The helper validates each catalog entry before invoking APT. Installed and
candidate versions come from `dpkg-query` and `apt-cache policy`.
APT uses cached repository indexes rather than refreshing them for every
operation; Debian packages remain installable with valid cached Debian indexes
when the Aevora repository is offline. Uncached packages still require an
available repository. The localhost API itself is not a per-user authorization
boundary: local processes can request the catalog-limited operations.

Development mode is the default outside the ISO and never attempts native APT
operations. The ISO systemd unit explicitly enables native mode.
