#!/bin/bash
# Runs on every boot as root, before the assistant (auszugsdruck-firstboot.service).
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

APP=/opt/auszugsdruck/app
PY=/opt/auszugsdruck/venv/bin/python
HELPER=/usr/local/lib/auszugsdruck/helper
STATE=/var/lib/auszugsdruck
CONFIG=/etc/auszugsdruck/config.yaml

ensure_otp_key() {
	command -v rpi-otp-private-key >/dev/null || return 0
	grep -qa "Raspberry Pi 5" /proc/device-tree/model 2>/dev/null || return 0
	rpi-otp-private-key -c >/dev/null 2>&1 && return 0 # exit 0 = key already set
	# Secrets made with the fallback key file would become unreadable once OTP is set.
	[[ -e $STATE/secrets.bin ]] && return 0
	# Irreversible and per device, as intended (PLAN.md section 0): OTP bits never go
	# back to 0, and this key is what makes secrets.bin readable only on this Pi.
	# Without -f the tool refuses to overwrite a non-zero key, so a failed read above
	# cannot clobber an existing key. The key is briefly on argv; nothing else runs yet.
	rpi-otp-private-key -y -w "$(od -An -v -tx1 -N32 /dev/urandom | tr -d ' \n')" >/dev/null ||
		echo "firstboot: could not program the OTP key, secrets fall back to a key file" >&2
}

full_connectivity_within() { # seconds
	local end=$((SECONDS + $1))
	while ((SECONDS < end)); do
		[[ $(nmcli networking connectivity check 2>/dev/null) == full ]] && return 0
		sleep 2
	done
	return 1
}

ensure_otp_key

reset=no
if (cd "$APP" && "$PY" scripts/reset-button.py); then
	echo "firstboot: reset button held, starting setup hotspot"
	# $STATE belongs to the unprivileged user: never follow a symlink planted there
	rm -f "$STATE/setup-mode"
	# "button" = physical presence: the assistant allows the wizard without admin login
	(set -C && echo button >"$STATE/setup-mode")
	reset=yes
fi

# Same rule as the assistant: an "admin"/"wizard" flag older than 2 h is stale.
if [[ -f $STATE/setup-mode && ! -L $STATE/setup-mode ]] &&
	[[ $(head -c 16 "$STATE/setup-mode") != button* ]] &&
	[[ -n $(find "$STATE/setup-mode" -mmin +120) ]]; then
	rm -f "$STATE/setup-mode"
fi

[[ ! -e $CONFIG || -e $STATE/setup-mode ]] || exit 0 # normal operation

# Ethernet or a known WLAN with internet: setup continues at http://auszugsbox.local
if [[ $reset == no ]] && full_connectivity_within 30; then
	exit 0
fi
# the radio may not be ready yet right after boot: retry until the list is non-empty
for _ in 1 2 3 4 5; do
	nets=$("$HELPER" wifi-scan 2>/dev/null) || nets=""
	[[ -n $nets && $nets != "[]" ]] && break
	sleep 3
done
"$HELPER" hotspot-on
