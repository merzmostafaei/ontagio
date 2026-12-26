#!/bin/sh
# deploy/make-release.sh FOLDER      packs what is committed here, with the agent (a repository of its own), as ontagio-VERSION.tar.gz.
# Prints the name of the file. Run it in a clone made with: git clone --recurse-submodules
set -eu
cd "$(dirname "$0")/.."
OUT=${1:?give a folder}
die() { echo "make-release: $*" >&2; exit 1; }
want=$(git rev-parse HEAD:agent 2> /dev/null) || die "this is not a clone of Ontagio"
[ -f agent/ontagio_agent.py ] || die "the folder agent/ is empty. Run: git submodule update --init"
git -C agent cat-file -e "$want^{commit}" 2> /dev/null || die "agent/ is older than this version needs. Run: git submodule update --init"
VERSION=$(TZ=UTC git log -1 --date=format-local:%Y%m%d-%H%M --format=%cd-%h)
TEMP=$(mktemp -d)
trap 'rm -rf -- "${TEMP:?}"' EXIT
git archive --format=tar HEAD > "$TEMP/a.tar"
git -C agent archive --format=tar --prefix=agent/ "$want" > "$TEMP/b.tar"
mkdir "$TEMP/all"
tar -xf "$TEMP/a.tar" -C "$TEMP/all"
tar -xf "$TEMP/b.tar" -C "$TEMP/all"
rm -rf -- "${TEMP:?}/all/design"
(cd "$TEMP/all" && tar --sort=name --owner=0 --group=0 --numeric-owner -czf "$TEMP/out.tar.gz" -- *)
mv "$TEMP/out.tar.gz" "$OUT/ontagio-$VERSION.tar.gz"
echo "$OUT/ontagio-$VERSION.tar.gz"
