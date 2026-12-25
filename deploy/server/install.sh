#!/bin/sh
# install.sh /path/ontagio-VERSION.tar.gz     first installation, as root, ON THE SERVER.
# It can be run again: it keeps settings, data and the release in use. It does not start Ontagio and does not touch
# the firewall or SSH.
set -eu
HERE=$(dirname "$(readlink -f "$0")")
. "$HERE/lib.sh"
require_target
[ $# -eq 1 ] || die "usage: install.sh /path/ontagio-VERSION.tar.gz"
VERSION=$(version_of "$1")
[ -f "$1" ] || die "there is no file $1"
[ -f "$SERVER/server.env" ] || die "$SERVER/server.env is missing. Copy server.env.example and fill it in."
DOMAIN=$(setting DOMAIN)
printf '%s\n' "$DOMAIN" | grep -Eqx '([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]' || die "server.env: DOMAIN is not a name in small letters"
case "$DOMAIN" in *.example) die "server.env: DOMAIN is still the example" ;; esac
# Nobody may be told to block Ontagio itself, and Ontagio does not look its own name up.
OWN=
for a in $(setting PUBLIC_ADDRESSES); do
    [ -n "$(kind_of "$a")" ] || die "server.env: PUBLIC_ADDRESSES: $a is not an address, or only an example"
    OWN="$OWN${OWN:+, }\"$a\""
done
[ -n "$OWN" ] || die "server.env: PUBLIC_ADDRESSES is empty. Read them with: ip -br address show scope global"
command -v caddy > /dev/null || die "install Caddy first (docs/deploy.md, step 4)"

# Ontagio runs its own cluster. Without this, the package would also start an unused one on port 5432.
if [ ! -e "$ROOT/etc/postgresql-common/createcluster.conf" ]; then
    mkdir -p "$ROOT/etc/postgresql-common"
    echo "create_main_cluster = false" > "$ROOT/etc/postgresql-common/createcluster.conf"
fi
DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends postgresql python3-venv curl nftables

id ontagio > /dev/null 2>&1 ||
    useradd --system --user-group --home-dir "$DATA" --no-create-home --shell /usr/sbin/nologin ontagio
mkdir -p "$RELEASES" "$DATA" "$(dirname "$SETTINGS")" "$UNITS" "$ROOT/usr/local/sbin" "$ROOT/etc/caddy/ontagio.d"
chown ontagio:ontagio "$DATA" "$(dirname "$SETTINGS")"
chmod 700 "$DATA" "$(dirname "$SETTINGS")"
[ -e "$SERVER/offsite.env" ] || install -m 644 "$HERE/offsite.env.example" "$SERVER/offsite.env"
if [ ! -e "$SETTINGS" ]; then
    (umask 077; printf '{\n  "base_url": "https://%s",\n  "response": {"own_addresses": [%s]}\n}\n' "$DOMAIN" "$OWN" > "$SETTINGS")
    chown ontagio:ontagio "$SETTINGS"
fi

take_lock
NOW=$(current)
if [ -n "$NOW" ]; then
    say "release $NOW is in use and stays. For another release use update.sh."
else
    ready "$VERSION" || make_release "$1" "$VERSION"
    switch_to "$VERSION"
    say "release $VERSION is in place"
fi
ln -sfn "$OPT/current/deploy/server/ontagio.sh" "$ROOT/usr/local/sbin/ontagio"

CADDY=$ROOT/etc/caddy/Caddyfile
if [ -e "$CADDY" ] && grep -q '^# Ontagio proxy' "$CADDY"; then
    say "$CADDY is already ours and stays as it is"
else
    sed "s/ontagio\.example/$DOMAIN/g" "$HERE/Caddyfile" > "$CADDY.new"
    caddy validate --adapter caddyfile --config "$CADDY.new" > /dev/null || die "Caddy refuses $CADDY.new. The old file stays."
    [ ! -e "$CADDY" ] || cp -p "$CADDY" "$CADDY.before-ontagio"
    mv "$CADDY.new" "$CADDY"
fi
say "installed, not started. Next: docs/deploy.md, step 6 (first users)."
