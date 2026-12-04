#!/bin/bash -e
# pi-gen sub-stage: copy the app into the rootfs and run scripts/install.sh in the chroot.
# Packages come from 00-packages-nr, so install.sh runs with DISKRESCUE_NO_APT=1.
# Input: files/app = rescue scripts pyproject.toml (copied by the release workflow, or by
# hand for a local build; or set DISKRESCUE_SRC in the pi-gen config to another path).
# SPDX-License-Identifier: Apache-2.0

SRC=${DISKRESCUE_SRC:-files/app}
if [ ! -f "${SRC}/scripts/install.sh" ]; then
	echo "01-run.sh: no app in ${SRC}" >&2
	exit 1
fi

rm -rf "${ROOTFS_DIR}/tmp/diskrescue-src"
cp -a "${SRC}" "${ROOTFS_DIR}/tmp/diskrescue-src"
on_chroot <<-'CHROOT'
	DISKRESCUE_NO_APT=1 bash /tmp/diskrescue-src/scripts/install.sh /tmp/diskrescue-src
	rm -rf /tmp/diskrescue-src
CHROOT

# The first user only exists because pi-gen needs one: no password login, no SSH.
# udisks2 would auto-mount the defective disk: never on this box (mdadm/lvm2 stay, tamed
# by install.sh; dmraid is unmaintained, mdadm handles Intel/DDF metadata).
on_chroot <<-CHROOT
	passwd -l "${FIRST_USER_NAME}"
	systemctl disable ssh.service 2>/dev/null || true
	for p in rpi-connect-lite rpi-connect cloud-init rpi-cloud-init-mods udisks2 dmraid; do
		apt-get purge -y "\$p" 2>/dev/null || true
	done
	mkdir -p /etc/cloud
	touch /etc/cloud/cloud-init.disabled
	systemctl disable sshswitch.service 2>/dev/null || true
	systemctl mask sshswitch.service
CHROOT
