#!/bin/bash
# Installs the Auszugsdruck-Box onto Raspberry Pi OS (run as root). Used by the image
# build inside the chroot and on a plain Pi OS for testing. Idempotent.
#   install.sh [source dir]     (default: the checkout this script lives in)
# AUSZUGSDRUCK_NO_APT=1 skips apt (update.sh, or when the image stage installed packages).
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

SRC=$(cd "${1:-$(dirname "$(readlink -f "$0")")/..}" && pwd)
BASE=/opt/auszugsdruck
APP=$BASE/app
VENV=$BASE/venv
LIB=/usr/local/lib/auszugsdruck
UNITS=/etc/systemd/system
USER_NAME=auszugsdruck
PACKAGES=(python3-venv python3-flask python3-yaml python3-cryptography python3-requests
	python3-waitress python3-libgpiod network-manager cups cups-ipp-utils
	printer-driver-hpcups hplip avahi-daemon nftables sudo dnsmasq-base wpasupplicant
	openssh-server) # dnsmasq-base: NM shared mode; openssh-server: admin toggle, off by default

[[ $EUID -eq 0 ]] || { echo "install.sh: run as root" >&2; exit 1; }
[[ -d $SRC/common && -f $SRC/pyproject.toml ]] || { echo "install.sh: $SRC is no app" >&2; exit 1; }

if [[ ${AUSZUGSDRUCK_NO_APT:-0} != 1 ]]; then
	apt-get update
	DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${PACKAGES[@]}"
fi

# user: lpadmin for CUPS queues, video for /dev/vcio (OTP key via rpi-otp-private-key)
id -u "$USER_NAME" >/dev/null 2>&1 ||
	useradd --system --home-dir /var/lib/auszugsdruck --no-create-home \
		--shell /usr/sbin/nologin --user-group "$USER_NAME"
for g in lpadmin video; do
	if getent group "$g" >/dev/null; then usermod -aG "$g" "$USER_NAME"; fi
done

install -d -o root -g "$USER_NAME" -m 0770 /etc/auszugsdruck
install -d -o "$USER_NAME" -g "$USER_NAME" -m 0750 /var/lib/auszugsdruck \
	/var/lib/auszugsdruck/queue /var/lib/auszugsdruck/gedruckt /var/lib/auszugsdruck/status

# venv: Debian packages for everything except the pinned fints
[[ -x $VENV/bin/python ]] || python3 -m venv --system-site-packages "$VENV"
fints_pin=$(grep -o 'fints==[0-9.]*' "$SRC/pyproject.toml")
"$VENV/bin/pip" install --disable-pip-version-check --quiet "$fints_pin"

# app: stage next to the live copy, then swap in one rename; previous version → app.old
rm -rf "$APP.new"
mkdir -p "$APP.new"
cp -a "$SRC/common" "$SRC/sync" "$SRC/printer" "$SRC/assistant" "$SRC/scripts" \
	"$SRC/pyproject.toml" "$APP.new/"
find "$APP.new" -name __pycache__ -prune -exec rm -rf {} +
# blz.csv is generated at image build: a plain git checkout has none, keep the installed one
if [[ ! -e $APP.new/assistant/data/blz.csv && -e $APP/assistant/data/blz.csv ]]; then
	mkdir -p "$APP.new/assistant/data"
	cp -a "$APP/assistant/data/blz.csv" "$APP.new/assistant/data/"
fi
chown -R root:root "$APP.new"
chmod -R go-w "$APP.new"
if [[ -d $APP ]]; then
	mv --exchange "$APP.new" "$APP" # renameat2(RENAME_EXCHANGE), coreutils >= 9.5 (Trixie)
	rm -rf "$APP.old"
	mv "$APP.new" "$APP.old"
else
	mv "$APP.new" "$APP"
fi

# root helper + system files
install -d -m 0755 "$LIB"
install -m 0755 "$APP/scripts/helper" "$LIB/helper"
install -m 0644 "$APP/scripts/hotspot.sh" "$LIB/hotspot.sh"
install -m 0644 -t "$UNITS" "$APP"/scripts/systemd/*.service "$APP"/scripts/systemd/*.timer \
	"$APP"/scripts/systemd/*.path
visudo -cf "$APP/scripts/sudoers-auszugsdruck" >/dev/null
install -m 0440 "$APP/scripts/sudoers-auszugsdruck" /etc/sudoers.d/auszugsdruck
install -m 0644 "$APP/scripts/nftables.conf" /etc/nftables.conf
install -D -m 0644 "$APP/scripts/dnsmasq-shared-auszugsbox.conf" \
	/etc/NetworkManager/dnsmasq-shared.d/auszugsbox.conf

# hostname → http://auszugsbox.local via avahi
echo auszugsbox >/etc/hostname
if grep -q '^127\.0\.1\.1' /etc/hosts; then
	sed -i 's/^127\.0\.1\.1.*/127.0.1.1\tauszugsbox/' /etc/hosts
else
	printf '127.0.1.1\tauszugsbox\n' >>/etc/hosts
fi

# Pi OS keeps WLAN rfkill-blocked until a country is set; the hotspot needs it
if command -v raspi-config >/dev/null; then
	raspi-config nonint do_wifi_country "${WIFI_COUNTRY:-DE}" || true
fi

# systemctl enable works offline in the chroot; daemon-reload only with a running systemd
if [[ -d /run/systemd/system ]]; then systemctl daemon-reload; fi
systemctl enable auszugsdruck-firstboot.service auszugsdruck-assistant.service \
	nftables.service avahi-daemon.service NetworkManager.service
# Timers and the .path unit are enabled by `helper apply` at the end of the wizard.
# SSH stays off until the admin turns it on; only on a fresh box, to keep that choice.
if [[ ! -e /etc/auszugsdruck/config.yaml ]]; then
	systemctl disable ssh.service 2>/dev/null || true
fi
echo "install.sh: done ($SRC -> $APP)"
