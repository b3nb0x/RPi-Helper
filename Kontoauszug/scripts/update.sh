#!/bin/bash
# Local update, no downloads of its own (PLAN.md section 4: no cloud).
#   update.sh <app.tar.gz | checkout dir>   install that version, keep the old one
#   update.sh --rollback                     switch back to the previous version
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

APP=/opt/auszugsdruck/app
[[ $EUID -eq 0 ]] || { echo "update.sh: run as root" >&2; exit 1; }
[[ $# -eq 1 ]] || { echo "usage: update.sh <app.tar.gz | dir> | --rollback" >&2; exit 64; }

restart() {
	systemctl daemon-reload
	systemctl try-restart auszugsdruck-assistant.service
}

if [[ $1 == --rollback ]]; then
	[[ -d $APP.old ]] || { echo "update.sh: no previous version" >&2; exit 1; }
	mv --exchange "$APP.old" "$APP"
	restart
	echo "update.sh: rolled back (the other version is now in $APP.old)"
	exit 0
fi

src=$1
if [[ -f $src ]]; then
	tmp=$(mktemp -d)
	trap 'rm -rf "$tmp"' EXIT
	tar -xzf "$src" -C "$tmp" --no-same-owner
	# accept both a flat tarball and one with a top-level folder
	src=$(dirname "$(find "$tmp" -maxdepth 2 -name pyproject.toml -print -quit)")
fi
[[ -x $src/scripts/install.sh ]] || { echo "update.sh: $1 contains no app" >&2; exit 1; }

# The new version's installer copies the app, pip-installs the fints pin, swaps the app
# in and keeps the previous one as app.old. Note: the venv is shared, so --rollback
# restores the code but not an older fints pin.
AUSZUGSDRUCK_NO_APT=1 "$src/scripts/install.sh" "$src"
restart
echo "update.sh: done; undo with: update.sh --rollback"
