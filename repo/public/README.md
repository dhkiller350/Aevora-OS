# Aevora repository public key

Only the repository **public** signing key may be copied into this directory or
the ISO tree. Generate it on the trusted Raspberry Pi or repository build
machine with `scripts/setup-aevora-repo-key.sh`.

Copy the generated binary public keyring from:

`/srv/aevora/keys/aevora-archive-keyring.gpg`

to:

`iso/config/includes.chroot/usr/share/keyrings/aevora-archive-keyring.gpg`

Never copy the administrator GPG home, secret key packets, passphrases, or
private-key backups into the project, ISO, repository web root, or frontend.