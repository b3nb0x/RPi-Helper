#!/bin/bash
# Local update, no downloads of its own (PLAN.md section 4: no cloud).
#   update.sh <app.tar.gz | checkout dir>   install that version, keep the old one
#   update.sh --rollback                     switch back to the previous version
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

APP=/opt/auszugsdruck/app
# AUSZUGSDRUCK_TEST: tests run the source checks unprivileged (install.sh refuses non-root)
[[ $EUID -eq 0 || -n ${AUSZUGSDRUCK_TEST:-} ]] || { echo "update.sh: run as root" >&2; exit 1; }
[[ $# -eq 1 ]] || { echo "usage: update.sh <app.tar.gz | dir> | --rollback" >&2; exit 64; }

DROPIN=/etc/systemd/system/auszugsdruck-assistant.service.d/ohne-nginx.conf
if [[ -n ${AUSZUGSDRUCK_TEST:-} ]]; then # tests: own paths, fake systemctl in PATH
	APP=${AUSZUGSDRUCK_TEST_APP:-$APP}
	DROPIN=${AUSZUGSDRUCK_TEST_DROPIN:-$DROPIN}
fi

restart() {
	systemctl daemon-reload
	# first the assistant (it leaves port 80 when nginx is there), then nginx takes port 80.
	# restart, not try-restart: after `apt install nginx` nginx may not be running yet.
	systemctl try-restart auszugsdruck-assistant.service
	if [[ ! -e $DROPIN ]] && systemctl -q is-enabled nginx.service 2>/dev/null; then
		if ! systemctl restart nginx.service || ! systemctl -q is-active nginx.service; then
			# nobody would listen on port 80 (SSH is off by default): the assistant takes it
			echo "update.sh: WARNING: nginx does not start; the assistant serves port 80 (no HTTPS)." \
				"Next update.sh tries nginx again. Reason:" >&2
			/usr/sbin/nginx -t 2>&1 | tail -n 3 >&2 || true
			install -D -m 0644 "$APP/scripts/nginx/ohne-nginx.conf" "$DROPIN"
			systemctl disable --now nginx.service || true # not again at the next boot
			systemctl daemon-reload
			systemctl restart auszugsdruck-assistant.service
		fi
	fi
}

if [[ $1 == --rollback ]]; then
	[[ -d $APP.old ]] || { echo "update.sh: no previous version" >&2; exit 1; }
	# The previous version predates nginx: its assistant, helper and units do not fit the
	# installed nginx setup (the box would end up without port 80). Install an older
	# package with update.sh instead, after removing nginx.
	if [[ -d $APP/scripts/nginx && ! -d $APP.old/scripts/nginx ]]; then
		echo "update.sh: rollback across the switch to nginx is not possible" >&2
		exit 1
	fi
	mv -T --exchange "$APP.old" "$APP"
	restart
	echo "update.sh: rolled back (the other version is now in $APP.old)"
	exit 0
fi

die() { echo "update.sh: $*" >&2; exit 1; }

src=$1
if [[ -f $src ]]; then
	# "<tarball>.sha256" as written by: sha256sum app.tar.gz >app.tar.gz.sha256
	[[ -f $src.sha256 ]] || die "$src.sha256 missing"
	read -r want _ <"$src.sha256" || true
	[[ ${want:-} =~ ^[0-9a-f]{64}$ ]] || die "$src.sha256 is not a sha256 sum"
	tmp=$(mktemp -d)
	trap 'rm -rf "$tmp"' EXIT
	cp -- "$src" "$tmp/app.tar.gz" # check and extract the same bytes
	[[ $(sha256sum "$tmp/app.tar.gz") == "$want "* ]] || die "$src: sha256 mismatch"
	mkdir "$tmp/x"
	tar -xzf "$tmp/app.tar.gz" -C "$tmp/x" --no-same-owner
	# accept both a flat tarball and one with a top-level folder
	src=$(find "$tmp/x" -maxdepth 2 -name pyproject.toml -print -quit)
	[[ -n $src ]] || die "$1 contains no app"
	src=${src%/*}
else
	# install.sh runs as root from here: nobody else may be able to change it meanwhile
	[[ -d $src ]] || die "$src: no such file or directory"
	src=$(cd "$src" && pwd -P)
	[[ -z $(find "$src" \( ! -user 0 -o \( -perm /022 ! -type l \) \) -print -quit) ]] ||
		die "$src: everything must be root-owned and not group/other-writable"
	d=$src
	while [[ $d != / ]]; do # the parents too: a writable parent allows swapping $src
		d=${d%/*}
		d=${d:-/}
		[[ -n $(find "$d" -maxdepth 0 -user 0 \( ! -perm /022 -o -perm -1000 \)) ]] ||
			die "$d: must be root-owned and not group/other-writable"
	done
fi
[[ -z $(find "$src" -type l -print -quit) ]] || die "$1 contains symlinks"
[[ -x $src/scripts/install.sh ]] || die "$1 contains no app"

# The new version's installer copies the app, pip-installs requirements.lock, swaps the
# app in and keeps the previous one as app.old. Note: the venv is shared, so --rollback
# restores the code but not older locked packages.
AUSZUGSDRUCK_NO_APT=1 "$src/scripts/install.sh" "$src"
restart
# install.sh wrote a new /etc/nftables.conf
if [[ -d /run/systemd/system ]]; then
	systemctl reload nftables || nft -f /etc/nftables.conf
fi
echo "update.sh: done; undo with: update.sh --rollback"
