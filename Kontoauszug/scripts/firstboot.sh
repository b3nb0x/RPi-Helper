#!/bin/bash
# Runs on every boot as root, before the assistant and sync (auszugsdruck-firstboot.service).
#   firstboot.sh --reset-button   early in boot, before NetworkManager
#                                 (auszugsdruck-reset-button.service): button held → "button" flag
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

APP=/opt/auszugsdruck/app
PY=/opt/auszugsdruck/venv/bin/python
R="" # path prefix for tests only, never as root (same rule as the helper)
[[ $EUID -eq 0 ]] || R=${AUSZUGSDRUCK_ROOT:-}
HELPER=$R/usr/local/lib/auszugsdruck/helper
STATE=$R/var/lib/auszugsdruck
CONFIG=$R/etc/auszugsdruck/config.yaml
RUN_DIR=$R/run/auszugsdruck # root-owned tmpfs: never on the SD card
# root-only: NOT under $STATE, which the service user owns (it could swap the file)
KEY_DIR=$R/var/lib/auszugsdruck-key
CRED=$KEY_DIR/device.cred
CRED_NAME=auszugsdruck-device-key

ensure_otp_key() {
	command -v rpi-otp-private-key >/dev/null || return 0
	# same rule as common/secrets.py: only BCM2711 (Pi 4/400/CM4) and BCM2712 (Pi 5/500/CM5)
	grep -qaE "brcm,bcm271[12]" /proc/device-tree/compatible 2>/dev/null || return 0
	rpi-otp-private-key -c >/dev/null 2>&1 && return 0 # exit 0 = key already set
	# Secrets made with the fallback key file would become unreadable once OTP is set.
	[[ -e $STATE/secrets.bin ]] && return 0
	# Irreversible and per device, as intended (PLAN.md section 0): OTP bits never go
	# back to 0, and this key is what makes secrets.bin readable only on this Pi.
	# Without -f the tool refuses to overwrite a non-zero key, so a failed read above
	# cannot clobber an existing key. The key is briefly on argv; nothing else runs yet.
	rpi-otp-private-key -y -w "$(od -An -v -tx1 -N32 /dev/urandom | tr -d ' \n')" >/dev/null ||
		echo "firstboot: could not program the OTP key, the box cannot store credentials (update the firmware)" >&2
}

is_otp_board() { # same rule as ensure_otp_key and common/secrets.py
	grep -qaE "brcm,bcm271[12]" /proc/device-tree/compatible 2>/dev/null
}

has_tpm() { systemd-creds has-tpm2 >/dev/null 2>&1 || [[ -e $R/dev/tpmrm0 ]]; }

# Hex key (64 chars) on stdin → derived $RUN_DIR/device.key; nothing on invalid/zero input.
# The service user cannot read the OTP or the TPM, so root hands it a key derived from them,
# never the secret itself.
store_device_key() {
	local secret tmp
	secret=$(cat)
	secret=${secret//[[:space:]]/}
	[[ $secret =~ ^[0-9a-fA-F]{64}$ && ! $secret =~ ^0+$ ]] || return 0 # all zeros = not programmed
	tmp=$(umask 077 && mktemp "$RUN_DIR/.device.key.XXXXXX")
	# secret via stdin, off argv
	printf '%s' "$secret" | python3 -I -c 'import hashlib, hmac, sys
k = bytes.fromhex(sys.stdin.read())
print(hmac.new(k, b"auszugsdruck secrets v1", hashlib.sha256).hexdigest())' >"$tmp"
	chgrp auszugsdruck "$tmp"
	chmod 0640 "$tmp"
	mv -fT "$tmp" "$RUN_DIR/device.key"
}

# Boards without OTP: a random key sealed to the TPM, created once, never overwritten.
tpm_device_key() {
	local tmp
	if [[ ! -e $CRED ]]; then
		if [[ -e $STATE/secrets.bin ]]; then # made with the key file: a new key would lock it
			echo "firstboot: secrets.bin exists, no TPM key is created" >&2
			return 0
		fi
		install -d -m 0711 "$KEY_DIR" # 0711: the service user may stat device.cred (fail closed), not list or read
		tmp=$(umask 077 && mktemp "$KEY_DIR/.device.cred.XXXXXX")
		if od -An -v -tx1 -N32 /dev/urandom | tr -d ' \n' |
			systemd-creds encrypt --with-key=tpm2 --tpm2-pcrs=7 --name="$CRED_NAME" - "$tmp" 2>/dev/null; then
			sync -- "$tmp" # a power cut must not leave an empty cred behind
			mv -fT "$tmp" "$CRED"
			sync -- "$KEY_DIR"
		else
			rm -f "$tmp"
			echo "firstboot: could not seal the device key to the TPM, using the key file" >&2
			return 0
		fi
	fi
	if ! systemd-creds decrypt --name="$CRED_NAME" "$CRED" - 2>/dev/null | store_device_key ||
		[[ ! -e $RUN_DIR/device.key ]]; then
		echo "firstboot: $CRED cannot be decrypted (TPM cleared or disk moved), no device key; the box cannot read its credentials" >&2
	fi
}

write_device_key() {
	install -d -m 0755 "$RUN_DIR"
	if is_otp_board; then
		command -v rpi-otp-private-key >/dev/null || return 0
		rpi-otp-private-key 2>/dev/null | store_device_key || true
	elif [[ -e $CRED ]] || has_tpm; then
		tpm_device_key
	fi
}

# $STATE belongs to the unprivileged user (symlinks to FIFOs/devices): write in root-owned
# /var/lib, then rename, which replaces the entry without following it (as in the helper).
set_flag() {
	local tmp
	tmp=$(mktemp "${STATE%/*}/.auszugsdruck-setup-mode.XXXXXX")
	printf '%s\n' "$1" >"$tmp"
	chmod 0644 "$tmp"
	mv -fT "$tmp" "$STATE/setup-mode"
}

read_flag() { # first bytes of the setup flag; timeout: a FIFO swapped in must not hang boot
	[[ -f $STATE/setup-mode && ! -L $STATE/setup-mode ]] || return 0
	timeout 5 head -c 16 "$STATE/setup-mode" 2>/dev/null || true
}

# Pi OS Lite may ship NetworkManager without a connectivity check URI: then the check
# answers "unknown" forever, even when online. Fall back to "a default route exists and a
# well-known name resolves" in that case.
online() {
	local c
	c=$(nmcli networking connectivity check 2>/dev/null) || c=unknown
	[[ $c == full ]] && return 0
	# "none": NM may manage only Wi-Fi while ifupdown/networkd runs the LAN (generic Debian)
	[[ $c == unknown || $c == none ]] && [[ -n $(ip route show default 2>/dev/null) ]] &&
		timeout 5 getent hosts deb.debian.org >/dev/null
}

online_within() { # seconds
	local end=$((SECONDS + $1))
	while ((SECONDS < end)); do
		online && return 0
		sleep 2
	done
	return 1
}

if [[ ${1:-} == --reset-button ]]; then
	# own unit early in boot, so the 10 s window does not start after NetworkManager
	# PCs/VMs have no device tree and no GPIO header
	grep -qa "Raspberry Pi" /proc/device-tree/model 2>/dev/null || exit 0 # GPIO17 wiring is Pi-only
	if (cd "$APP" && "$PY" scripts/reset-button.py); then
		echo "firstboot: reset button held, setup hotspot follows"
		# "button" = physical presence: the assistant allows the wizard without admin login
		set_flag button
	fi
	exit 0
fi

ensure_otp_key
write_device_key

# Same rule as the assistant: "admin"/"wizard" flags expire after 2 h, "button" after 24 h.
if [[ -f $STATE/setup-mode && ! -L $STATE/setup-mode ]]; then
	max_age=120
	[[ $(read_flag) == button* ]] && max_age=1440
	[[ -z $(find "$STATE/setup-mode" -mmin +"$max_age") ]] || rm -f "$STATE/setup-mode"
fi

# The open setup WLAN only for a box without config or after a button reset. A configured
# box that lost its network (also during an admin re-setup) shows "WLAN fehlt" instead.
flag=$(read_flag)
[[ ! -e $CONFIG || $flag == button* ]] || exit 0

# Without a Wi-Fi device (PC, VM, wired SBC) the setup runs in the LAN.
if ! nmcli -t -f TYPE device 2>/dev/null | grep -x wifi >/dev/null; then
	echo "firstboot: no Wi-Fi device, no hotspot. Assistent: http://$(hostname).local or IP address"
	exit 0
fi

# Hotspot only after a button reset or when offline. Otherwise (no config yet) the wizard
# runs in the home LAN at http://auszugsbox.local.
if [[ $flag != button* ]] && online_within 30; then
	exit 0
fi
# the radio may not be ready yet right after boot: retry until the list is non-empty
for _ in 1 2 3 4 5; do
	nets=$("$HELPER" wifi-scan 2>/dev/null) || nets=""
	[[ -n $nets && $nets != "[]" ]] && break
	sleep 3
done
"$HELPER" hotspot-on
