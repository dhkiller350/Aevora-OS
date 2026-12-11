#!/usr/bin/env bash
# Configure a private-network, read-only Nginx endpoint for the Aevora APT repo.
set -Eeuo pipefail

DEPLOY_USER="${AEVORA_PI_DEPLOY_USER:-aevora}"
WEB_ROOT="${AEVORA_PI_WEB_ROOT:-/srv/aevora/www}"
REPOSITORY_LINK="${WEB_ROOT}/repo"
RELEASES_ROOT="${REPOSITORY_LINK}.releases"
NGINX_CONFIG="/etc/nginx/conf.d/aevora-repo.conf"

fail() {
  printf '[setup-aevora-repo-server] ERROR: %s\n' "$*" >&2
  exit 1
}

[[ "$(id -u)" -eq 0 ]] || fail "run on the Pi as root: sudo scripts/setup-aevora-repo-server.sh"
[[ "$WEB_ROOT" =~ ^/[A-Za-z0-9._/-]+$ && "$WEB_ROOT" != "/" ]] ||
  fail "web root must be a safe absolute path."
[[ "$WEB_ROOT" != *"/../"* && "$WEB_ROOT" != */.. ]] || fail "unsafe web root."
id "$DEPLOY_USER" >/dev/null 2>&1 || fail "deployment user '$DEPLOY_USER' does not exist."
[[ ! -e "$NGINX_CONFIG" ]] || fail "$NGINX_CONFIG already exists; review it instead of overwriting it."
command -v apt-get >/dev/null 2>&1 || fail "this setup requires Debian or Raspberry Pi OS."
if command -v ss >/dev/null 2>&1 && ss -ltnH 'sport = :8080' | grep -q .; then
  fail "port 8080 is already in use. Add the /repo/ location to the existing web server instead of starting a second listener."
fi
if [[ -e "$WEB_ROOT" ]]; then
  [[ -d "$WEB_ROOT" ]] || fail "web root exists but is not a directory: $WEB_ROOT"
  [[ "$(stat -c %U "$WEB_ROOT")" == "$DEPLOY_USER" ]] ||
    fail "existing web root is not owned by '$DEPLOY_USER'; choose a new AEVORA_PI_WEB_ROOT or review permissions manually."
fi

apt-get update
DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends nginx rsync

install -d -o "$DEPLOY_USER" -g www-data -m 2775 "$WEB_ROOT"
install -d -o "$DEPLOY_USER" -g www-data -m 2775 "$RELEASES_ROOT"

config_tmp="$(mktemp /etc/nginx/conf.d/.aevora-repo.XXXXXX)"
cleanup() {
  rm -f -- "$config_tmp"
}
trap cleanup EXIT
cat >"$config_tmp" <<EOF
# Read-only Aevora package repository. Keep this private to the LAN/VPN unless
# a separately configured HTTPS endpoint is used.
server {
    listen 8080;
    server_name _;

    location = /repo {
        return 301 /repo/;
    }

    location ^~ /repo/ {
        alias ${REPOSITORY_LINK}/;
        autoindex off;
        limit_except GET HEAD {
            deny all;
        }
        add_header X-Content-Type-Options nosniff always;
    }

    location / {
        return 404;
    }
}
EOF
install -o root -g root -m 0644 "$config_tmp" "$NGINX_CONFIG"
if ! nginx -t; then
  rm -f -- "$NGINX_CONFIG"
  fail "Nginx configuration check failed; removed the new configuration."
fi
if ! systemctl enable --now nginx || ! systemctl reload nginx; then
  rm -f -- "$NGINX_CONFIG"
  if nginx -t; then
    systemctl reload nginx || true
  fi
  fail "Nginx could not start with the repository configuration; removed the new configuration."
fi
trap - EXIT
rm -f -- "$config_tmp"

printf '[setup-aevora-repo-server] Nginx serves %s at http://<pi-lan-address>:8080/repo/\n' "$REPOSITORY_LINK"
printf '[setup-aevora-repo-server] Do not port-forward HTTP/8080 to the public internet. Use a VPN or configure a domain with HTTPS.\n'
