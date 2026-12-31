#!/bin/sh
# sudo ./deploy/laptop/update.sh      after: git checkout VERSION && git submodule update --init   (docs/laptop.md, part 6)
# Installs the version of this clone. A backup is made first, and if the new version does not work the old one comes back by itself.
set -eu
HERE=$(dirname "$(readlink -f "$0")")
. "$HERE/../server/lib.sh"
. "$HERE/common.sh"
require_target
[ -n "$(current)" ] || die "nothing is installed yet. Use install.sh"
archive_of_clone
trap 'rm -rf -- "${ARCHIVE_DIR:?}"' EXIT
VERSION=$(version_of "$ARCHIVE")
[ "$VERSION" != "$(current)" ] || { say "this version ($VERSION) is already in use"; exit 0; }
"$HERE/update.sh" "$ARCHIVE"
before=$(cat "$UNITS/ontagio.service.d/laptop.conf" 2> /dev/null || :)
install_laptop_units
if [ "$before" != "$(cat "$UNITS/ontagio.service.d/laptop.conf")" ]; then
    systemctl restart ontagio
    wait_healthy || die "Ontagio does not answer. See: journalctl -u ontagio -n 50"
fi
systemctl restart ontagio-tunnel ontagio-mailpit
systemctl try-restart ontagio-awake ontagio-intake
start_backup_wish
say "updated to $VERSION. Your servers are offered the new agent: on each one, sudo ontagio-agent update"
