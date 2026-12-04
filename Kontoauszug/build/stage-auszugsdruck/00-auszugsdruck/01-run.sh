#!/bin/bash -e
# pi-gen sub-stage: copy the app into the rootfs and run scripts/install.sh in the chroot.
# Packages come from 00-packages-nr, so install.sh runs with AUSZUGSDRUCK_NO_APT=1.
# Inputs (prepared by the release workflow, or by hand for a local build):
#   files/app         the app: common sync printer assistant scripts pyproject.toml
#                     requirements.lock,
#                     with assistant/data/blz.csv from build/fetch-blz.py
#                     (or set AUSZUGSDRUCK_SRC in the pi-gen config to another path)
#   files/product-id  optional FinTS product ID (one line) → /etc/default/auszugsdruck;
#                     never printed
# SPDX-License-Identifier: Apache-2.0

SRC=${AUSZUGSDRUCK_SRC:-files/app}
if [ ! -f "${SRC}/scripts/install.sh" ]; then
	echo "01-run.sh: no app in ${SRC}" >&2
	exit 1
fi
if [ ! -s "${SRC}/assistant/data/blz.csv" ]; then
	echo "01-run.sh: ${SRC}/assistant/data/blz.csv missing, run build/fetch-blz.py" >&2
	exit 1
fi

rm -rf "${ROOTFS_DIR}/tmp/auszugsdruck-src"
cp -a "${SRC}" "${ROOTFS_DIR}/tmp/auszugsdruck-src"
on_chroot <<-'CHROOT'
	AUSZUGSDRUCK_NO_APT=1 bash /tmp/auszugsdruck-src/scripts/install.sh /tmp/auszugsdruck-src
	rm -rf /tmp/auszugsdruck-src
CHROOT

# The first user only exists because pi-gen needs one: no password login, no SSH.
# The only way in is the assistant on port 80 (and SSH if the admin turns it on there).
on_chroot <<-CHROOT
	passwd -l "${FIRST_USER_NAME}"
	systemctl disable ssh.service 2>/dev/null || true
	# "keine Fernwartung": stage2 ships Raspberry Pi Connect, remove it. cups-browsed: frequent
	# CUPS attack surface, not needed. cloud-init: stage2 installs it despite
	# ENABLE_CLOUD_INIT=0 and it could add users/SSH from the boot partition.
	for p in rpi-connect-lite rpi-connect cups-browsed cloud-init rpi-cloud-init-mods; do
		apt-get purge -y "\$p" 2>/dev/null || true
	done
	mkdir -p /etc/cloud
	touch /etc/cloud/cloud-init.disabled # backstop if it ever comes back
	# a file "ssh" on the boot partition would otherwise turn SSH on
	systemctl disable sshswitch.service 2>/dev/null || true
	systemctl mask sshswitch.service
CHROOT

if [ -s files/product-id ]; then
	PRODUCT_ID=$(tr -d '\r\n' <files/product-id)
	# goes into a systemd EnvironmentFile: only plain alphanumerics, value never echoed
	if ! [[ ${PRODUCT_ID} =~ ^[A-Za-z0-9]{1,64}$ ]]; then
		echo "01-run.sh: files/product-id is not alphanumeric (1-64 chars)" >&2
		exit 1
	fi
	# root:root 0644 outside the service-writable /etc/auszugsdruck (else the service user
	# could swap the file and inject e.g. LD_PRELOAD into the units). The ID is not secret:
	# anyone with the public image can read it.
	ENV_FILE="${ROOTFS_DIR}/etc/default/auszugsdruck"
	mkdir -p "${ROOTFS_DIR}/etc/default"
	(umask 022 && printf 'AUSZUGSDRUCK_PRODUCT_ID=%s\n' "${PRODUCT_ID}" >"${ENV_FILE}")
	chmod 0644 "${ENV_FILE}"
	on_chroot <<-'CHROOT'
		chown root:root /etc/default/auszugsdruck
	CHROOT
else
	echo "01-run.sh: no FinTS product ID given, the box will report it as missing"
fi
