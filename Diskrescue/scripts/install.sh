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
# No udisks2: nothing may auto-mount a disk. mdadm/lvm2 only with auto-assembly switched
# off first (no_auto_assembly below), for RAID from disk images.
PACKAGES=(gddrescue testdisk smartmontools ntfs-3g exfatprogs rsync python3-flask
	python3-waitress avahi-daemon nftables sudo network-manager unattended-upgrades
	mdadm lvm2 sleuthkit libfsapfs-utils)
# udev rules and units that would assemble, activate or check arrays on their own
UDEV_OFF=(64-md-raid-assembly.rules 69-lvm.rules)
UNITS_OFF=(mdmonitor.service mdmonitor-oneshot.service mdmonitor-oneshot.timer
	mdcheck_start.service mdcheck_start.timer mdcheck_continue.service mdcheck_continue.timer
	mdadm-last-resort@.service mdadm-last-resort@.timer mdadm-grow-continue@.service
	lvm2-monitor.service lvm2-lvmpolld.service lvm2-lvmpolld.socket)

[[ $EUID -eq 0 ]] || { echo "install.sh: run as root" >&2; exit 1; }
[[ -d $SRC/rescue && -f $SRC/scripts/helper ]] || { echo "install.sh: $SRC is no app" >&2; exit 1; }

no_auto_assembly() { # before mdadm/lvm2 are installed: on a live Pi the NAS disks may be plugged in
	local f
	install -d /etc/udev/rules.d /etc/systemd/system /etc/mdadm /etc/lvm /etc/modprobe.d
	for f in "${UDEV_OFF[@]}"; do ln -sfn /dev/null "/etc/udev/rules.d/$f"; done
	for f in "${UNITS_OFF[@]}"; do ln -sfn /dev/null "/etc/systemd/system/$f"; done
	install -m 0644 "$SRC/scripts/mdadm.conf" /etc/mdadm/mdadm.conf
	install -m 0644 "$SRC/scripts/mdadm-default" /etc/default/mdadm
	install -m 0644 "$SRC/scripts/lvmlocal.conf" /etc/lvm/lvmlocal.conf
	install -m 0644 "$SRC/scripts/modprobe-diskrescue.conf" /etc/modprobe.d/diskrescue.conf
	install -D -m 0755 "$SRC/scripts/initramfs-hook" /etc/initramfs-tools/hooks/zz-diskrescue
	# in-kernel autodetect of old 0.90 arrays
	f=/boot/firmware/cmdline.txt
	if [[ -f $f ]] && ! grep -q 'raid=noautodetect' "$f"; then sed -i '1s/$/ raid=noautodetect/' "$f"; fi
}
no_auto_assembly

if [[ ${DISKRESCUE_NO_APT:-0} != 1 ]]; then
	apt-get update
	# confold: our lvmlocal.conf/mdadm.conf (package conffiles) are already in place
	DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
		-o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold "${PACKAGES[@]}"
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
	'Unattended-Upgrade::Automatic-Reboot "false";' \
	'Dpkg::Options { "--force-confdef"; "--force-confold"; };' >/etc/apt/apt.conf.d/20auto-upgrades

# hostname → http://diskrescue.local via avahi
echo diskrescue >/etc/hostname
if grep -q '^127\.0\.1\.1' /etc/hosts; then
	sed -i 's/^127\.0\.1\.1.*/127.0.1.1\tdiskrescue/' /etc/hosts
else
	printf '127.0.1.1\tdiskrescue\n' >>/etc/hosts
fi

# the initramfs was built when mdadm was installed: rebuild it with the settings above
if command -v update-initramfs >/dev/null; then update-initramfs -u -k all; fi
install -d -m 0700 /var/lib/diskrescue-root # disks once chosen as defective (scripts/helper)

if [[ -d /run/systemd/system ]]; then systemctl daemon-reload; fi
systemctl enable diskrescue.service nftables.service avahi-daemon.service NetworkManager.service
# an update on a running box: the old web app still sits in the replaced $APP (VM test);
# a running rescue job is its own unit and keeps going
if [[ -d /run/systemd/system ]]; then systemctl try-restart diskrescue.service; fi
echo "install.sh: done ($SRC -> $APP)"
