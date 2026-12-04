#!/bin/bash
# Installs Diskrescue onto Raspberry Pi OS Lite (run as root). Used by the image build in
# the chroot and on a plain Pi OS for testing. Idempotent.
#   install.sh [source dir]     (default: the checkout this script lives in)
# DISKRESCUE_NO_APT=1 skips apt (the image stage installs the packages itself).
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

SRC=$(cd "${1:-$(dirname "$(readlink -f "$0")")/..}" && pwd)
APP=/opt/diskrescue/app
LIB=/usr/local/lib/diskrescue
USER_NAME=diskrescue
# No udisks2, lvm2, mdadm: nothing may auto-mount or assemble the defective disk.
PACKAGES=(gddrescue testdisk smartmontools ntfs-3g exfatprogs rsync python3-flask
	python3-waitress avahi-daemon nftables sudo network-manager unattended-upgrades)

[[ $EUID -eq 0 ]] || { echo "install.sh: run as root" >&2; exit 1; }
[[ -d $SRC/rescue && -f $SRC/scripts/helper ]] || { echo "install.sh: $SRC is no app" >&2; exit 1; }

if [[ ${DISKRESCUE_NO_APT:-0} != 1 ]]; then
	apt-get update
	DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${PACKAGES[@]}"
fi

# video: vcgencmd get_throttled (under-voltage warning on the page)
id -u "$USER_NAME" >/dev/null 2>&1 ||
	useradd --system --home-dir /var/lib/diskrescue --no-create-home \
		--shell /usr/sbin/nologin --user-group "$USER_NAME"
if getent group video >/dev/null; then usermod -aG video "$USER_NAME"; fi
install -d -o "$USER_NAME" -g "$USER_NAME" -m 0750 /var/lib/diskrescue

rm -rf "$APP"
mkdir -p "$APP"
cp -a "$SRC/rescue" "$SRC/scripts" "$SRC/pyproject.toml" "$APP/"
find "$APP" -name __pycache__ -prune -exec rm -rf {} +
chown -R root:root "$APP"
chmod -R go-w "$APP"

install -d -m 0755 "$LIB"
install -m 0755 "$APP/scripts/helper" "$LIB/helper"
install -m 0755 "$APP/scripts/job" "$LIB/job"
visudo -cf "$APP/scripts/sudoers-diskrescue" >/dev/null
install -m 0440 "$APP/scripts/sudoers-diskrescue" /etc/sudoers.d/diskrescue
install -m 0644 "$APP/scripts/60-diskrescue-ro.rules" /etc/udev/rules.d/60-diskrescue-ro.rules
install -m 0644 "$APP/scripts/nftables.conf" /etc/nftables.conf
install -D -m 0644 "$APP/scripts/nm-diskrescue.conf" /etc/NetworkManager/conf.d/diskrescue.conf
install -m 0644 "$APP/scripts/diskrescue.service" /etc/systemd/system/diskrescue.service
printf '%s\n' 'APT::Periodic::Update-Package-Lists "1";' 'APT::Periodic::Unattended-Upgrade "1";' \
	'Unattended-Upgrade::Automatic-Reboot "false";' >/etc/apt/apt.conf.d/20auto-upgrades

# hostname → http://diskrescue.local via avahi
echo diskrescue >/etc/hostname
if grep -q '^127\.0\.1\.1' /etc/hosts; then
	sed -i 's/^127\.0\.1\.1.*/127.0.1.1\tdiskrescue/' /etc/hosts
else
	printf '127.0.1.1\tdiskrescue\n' >>/etc/hosts
fi

if [[ -d /run/systemd/system ]]; then systemctl daemon-reload; fi
systemctl enable diskrescue.service nftables.service avahi-daemon.service NetworkManager.service
echo "install.sh: done ($SRC -> $APP)"
