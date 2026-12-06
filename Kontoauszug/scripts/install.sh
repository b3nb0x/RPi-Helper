#!/bin/bash
# Installs the Auszugsdruck-Box onto Raspberry Pi OS or plain Debian 13 (amd64/arm64) on a
# dedicated machine or VM (run as root). Used by the image build inside the chroot. Idempotent.
#   install.sh [--force] [--hostname] [source dir]   (default: the checkout it lives in)
#   --force     replace a foreign /etc/nftables.conf (the box's firewall owns the whole ruleset)
#   --hostname  rename the host to auszugsbox (always done on a Raspberry Pi)
# AUSZUGSDRUCK_NO_APT=1 skips apt (update.sh, or when the image stage installed packages).
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

FORCE=0 SET_HOSTNAME=0
while [[ ${1:-} == --* ]]; do
	case $1 in
	--force) FORCE=1 ;;
	--hostname) SET_HOSTNAME=1 ;;
	*) echo "install.sh: unknown option $1" >&2; exit 2 ;;
	esac
	shift
done
SRC=$(cd "${1:-$(dirname "$(readlink -f "$0")")/..}" && pwd)
BASE=/opt/auszugsdruck
APP=$BASE/app
VENV=$BASE/venv
LIB=/usr/local/lib/auszugsdruck
UNITS=/etc/systemd/system
USER_NAME=auszugsdruck
# python3-bleach ... python3-text-unidecode: fints' dependencies from Debian; the rest
# (fints, sepaxml, lxml: too old in Trixie) is hash-pinned in requirements.lock.
PACKAGES=(python3-venv python3-flask python3-yaml python3-cryptography python3-requests
	python3-waitress python3-libgpiod python3-bleach python3-mt-940 python3-enum-tools
	python3-xmlschema python3-text-unidecode network-manager cups cups-ipp-utils
	printer-driver-hpcups hplip avahi-daemon nftables sudo dnsmasq-base wpasupplicant
	openssh-server unattended-upgrades lego nginx)
# dnsmasq-base: NM shared mode; openssh-server: admin toggle, off by default
# nginx: serves port 80 and (with a Let's Encrypt certificate, lego, common/tls.py) 443
# Optional, installed when the distribution has them: what systemd-creds --with-key=tpm2
# dlopens (TPM-bound device key on PCs/VMs with a TPM).
TPM_LIBS=(libtss2-esys-3.0.2-0t64 libtss2-rc0t64 libtss2-mu-4.0.1-0t64 libtss2-tctildr0t64
	libtss2-tcti-device0t64)

is_pi() { [[ -e /proc/device-tree/model ]] && grep -q "Raspberry Pi" /proc/device-tree/model; }

[[ $EUID -eq 0 ]] || { echo "install.sh: run as root" >&2; exit 1; }
[[ -d $SRC/common && -f $SRC/pyproject.toml ]] || { echo "install.sh: $SRC is no app" >&2; exit 1; }

# The box's nftables.conf flushes the whole ruleset: never replace someone else's firewall
# unasked. Ours (any version, once installed) and Debian's unchanged default are fine.
NFT=/etc/nftables.conf
if [[ $FORCE != 1 && -e $NFT && ! -d $APP ]] && ! cmp -s "$NFT" "$SRC/scripts/nftables.conf" &&
	[[ $(md5sum <"$NFT" | cut -d' ' -f1) != "$(dpkg-query -W -f='${Conffiles}' nftables 2>/dev/null |
		awk '$1 == "/etc/nftables.conf" {print $2}')" ]]; then
	echo "install.sh: $NFT has own rules; the box would replace them with its firewall." >&2
	echo "install.sh: meant for a dedicated machine. Back it up and rerun with --force." >&2
	exit 1
fi
# firewalls/NAT that live outside nftables.conf (Docker, libvirt, ufw, firewalld)
if [[ $FORCE != 1 && ! -d $APP ]]; then
	for svc in firewalld ufw docker libvirtd; do
		if systemctl is-enabled "$svc" >/dev/null 2>&1; then
			echo "install.sh: $svc is active; the box's firewall would break it. Dedicated machine only, or --force." >&2
			exit 1
		fi
	done
fi

if [[ ${AUSZUGSDRUCK_NO_APT:-0} != 1 ]]; then
	# NetworkManager new on this host (plain Debian with ifupdown/systemd-networkd): let it
	# handle only Wi-Fi (setup hotspot, WLAN step), the existing wired setup stays as it is.
	if ! grep -q 'ok installed' < <(dpkg-query -W -f='${Status}' network-manager 2>/dev/null); then
		mkdir -p /etc/NetworkManager/conf.d
		printf '%s\n' '[keyfile]' 'unmanaged-devices=except:type:wifi' \
			>/etc/NetworkManager/conf.d/90-auszugsdruck-wifi-only.conf
	fi
	apt-get update
	tpm=()
	for p in "${TPM_LIBS[@]}"; do
		if apt-cache show "$p" >/dev/null 2>&1; then tpm+=("$p"); fi
	done
	DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${PACKAGES[@]}" \
		"${tpm[@]}"
fi

# user: lpadmin for CUPS queues. No video group: the OTP is read by root (firstboot.sh),
# which hands the service a derived key in /run/auszugsdruck/device.key.
id -u "$USER_NAME" >/dev/null 2>&1 ||
	useradd --system --home-dir /var/lib/auszugsdruck --no-create-home \
		--shell /usr/sbin/nologin --user-group "$USER_NAME"
if getent group lpadmin >/dev/null; then usermod -aG lpadmin "$USER_NAME"; fi
gpasswd -d "$USER_NAME" video >/dev/null 2>&1 || true # added by older versions

install -d -o root -g "$USER_NAME" -m 0770 /etc/auszugsdruck
install -d -o "$USER_NAME" -g "$USER_NAME" -m 0750 /var/lib/auszugsdruck
# Inside the user's own directory root would follow planted symlinks (install -d chowns the
# target): create the subdirectories as the user.
runuser -u "$USER_NAME" -- install -d -m 0750 /var/lib/auszugsdruck/queue \
	/var/lib/auszugsdruck/gedruckt /var/lib/auszugsdruck/status

# venv: Debian packages, plus exact versions with hashes from the lock (no dependency
# resolution against PyPI as root)
[[ -x $VENV/bin/python ]] || python3 -m venv --system-site-packages "$VENV"
"$VENV/bin/pip" install --disable-pip-version-check --quiet --no-cache-dir --no-deps \
	--require-hashes -r "$SRC/requirements.lock"
rm -rf /root/.cache/pip

# app: stage next to the live copy, then swap in one rename; previous version → app.old
rm -rf "$APP.new"
mkdir -p "$APP.new"
cp -a "$SRC/common" "$SRC/sync" "$SRC/printer" "$SRC/assistant" "$SRC/scripts" \
	"$SRC/pyproject.toml" "$SRC/requirements.lock" "$APP.new/"
find "$APP.new" -name __pycache__ -prune -exec rm -rf {} +
# blz.csv is generated at image build: a plain git checkout has none, keep the installed one
if [[ ! -e $APP.new/assistant/data/blz.csv && -e $APP/assistant/data/blz.csv ]]; then
	mkdir -p "$APP.new/assistant/data"
	cp -a "$APP/assistant/data/blz.csv" "$APP.new/assistant/data/"
fi
chown -R root:root "$APP.new"
chmod -R go-w "$APP.new"
if [[ -d $APP ]]; then
	# renameat2(RENAME_EXCHANGE), coreutils >= 9.5 (Trixie); -T, else mv moves into $APP
	mv -T --exchange "$APP.new" "$APP"
	rm -rf "$APP.old"
	mv "$APP.new" "$APP.old"
else
	mv "$APP.new" "$APP"
fi

# root helper + system files
install -d -m 0755 "$LIB"
install -m 0755 "$APP/scripts/helper" "$LIB/helper"
install -m 0644 "$APP/scripts/hotspot.sh" "$LIB/hotspot.sh"
install -m 0644 "$APP/scripts/nftables-hotspot.nft" "$LIB/nftables-hotspot.nft"
install -m 0644 -t "$UNITS" "$APP"/scripts/systemd/*.service "$APP"/scripts/systemd/*.timer \
	"$APP"/scripts/systemd/*.path
visudo -cf "$APP/scripts/sudoers-auszugsdruck" >/dev/null
install -m 0440 "$APP/scripts/sudoers-auszugsdruck" /etc/sudoers.d/auszugsdruck
install -m 0644 "$APP/scripts/nftables.conf" /etc/nftables.conf
install -D -m 0644 "$APP/scripts/dnsmasq-shared-auszugsbox.conf" \
	/etc/NetworkManager/dnsmasq-shared.d/auszugsbox.conf
# printed PDFs are deleted after 90 days (the paper copy exists)
install -D -m 0644 "$APP/scripts/tmpfiles-auszugsdruck.conf" /usr/lib/tmpfiles.d/auszugsdruck.conf

# nginx in front: port 80 always, 443 only with a valid certificate (scripts/tls_root.py).
# Without nginx (update without apt on an old box) the assistant keeps port 80 itself.
DROPIN=$UNITS/auszugsdruck-assistant.service.d/ohne-nginx.conf
if [[ -x /usr/sbin/nginx ]]; then
	install -D -m 0644 "$APP/scripts/nginx/auszugsdruck.conf" /etc/nginx/sites-available/auszugsdruck
	install -D -m 0644 "$APP/scripts/nginx/proxy.conf" /etc/nginx/snippets/auszugsdruck-proxy.conf
	install -d -m 0755 /etc/nginx/auszugsdruck
	ln -sfn ../sites-available/auszugsdruck /etc/nginx/sites-enabled/auszugsdruck
	rm -f /etc/nginx/sites-enabled/default # also listens on 80 as default_server
	install -D -m 0644 "$APP/scripts/nginx/nginx-service.conf" \
		"$UNITS/nginx.service.d/auszugsdruck.conf"
	rm -f "$DROPIN"
	WEB_UNIT=nginx.service
else
	install -D -m 0644 /dev/stdin "$DROPIN" <<-'EOF'
		# written by install.sh: no nginx installed, the assistant serves port 80 itself (no HTTPS)
		[Service]
		Environment=AUSZUGSDRUCK_BIND=0.0.0.0 AUSZUGSDRUCK_PORT=80
		AmbientCapabilities=CAP_NET_BIND_SERVICE
	EOF
	WEB_UNIT=
	echo "install.sh: note: nginx is missing; port 80 is served by the assistant, no HTTPS." \
		"Install it with: apt install nginx, then run install.sh again."
fi
# security updates: the package's default origins (Debian-Security), no automatic reboot
printf '%s\n' 'APT::Periodic::Update-Package-Lists "1";' 'APT::Periodic::Unattended-Upgrade "1";' \
	'Unattended-Upgrade::Automatic-Reboot "false";' >/etc/apt/apt.conf.d/20auto-upgrades

# hostname → http://auszugsbox.local via avahi. A generic host keeps its name (avahi
# announces <hostname>.local); the Pi image gets it from pi-gen (TARGET_HOSTNAME).
if [[ $SET_HOSTNAME == 1 ]] || is_pi; then
	echo auszugsbox >/etc/hostname
	if grep -q '^127\.0\.1\.1' /etc/hosts; then
		sed -i 's/^127\.0\.1\.1.*/127.0.1.1\tauszugsbox/' /etc/hosts
	else
		printf '127.0.1.1\tauszugsbox\n' >>/etc/hosts
	fi
fi

# Pi: a cable plugged in later (also next to the home WLAN) must just work. NM would make an
# in-memory "Wired connection 1" anyway, unless a config sets no-auto-default; this profile
# does not depend on that. Metric 100 < Wi-Fi's 600: the cable wins. Generic Debian keeps
# its own wired setup (see the wifi-only conf above). /etc/rpi-issue (written by pi-gen):
# in the image build chroot /proc/device-tree is the build host's, so is_pi is false there.
KABEL=/etc/NetworkManager/system-connections/kabel.nmconnection
if { [[ -e /etc/rpi-issue ]] || is_pi; } && [[ ! -e $KABEL ]]; then
	mkdir -p "${KABEL%/*}"
	(umask 077 && printf '%s\n' '[connection]' 'id=kabel' 'uuid=5b0f3c1e-8a52-4d0e-9a51-6f1d2c7e4b10' \
		'type=ethernet' 'autoconnect=true' '' '[ethernet]' '' '[ipv4]' 'method=auto' \
		'route-metric=100' '' '[ipv6]' 'method=auto' 'route-metric=100' >"$KABEL")
fi

# Pi OS keeps WLAN rfkill-blocked until a country is set; the hotspot needs it
if command -v raspi-config >/dev/null; then
	raspi-config nonint do_wifi_country "${WIFI_COUNTRY:-DE}" || true
fi

# systemctl enable works offline in the chroot; daemon-reload only with a running systemd
if [[ -d /run/systemd/system ]]; then systemctl daemon-reload; fi
systemctl enable auszugsdruck-reset-button.service auszugsdruck-firstboot.service \
	auszugsdruck-assistant.service auszugsdruck-tls.timer nftables.service avahi-daemon.service \
	NetworkManager.service apt-daily.timer apt-daily-upgrade.timer ${WEB_UNIT:+"$WEB_UNIT"}
# Timers and the .path unit are enabled by `helper apply` at the end of the wizard.
# SSH stays off until the admin turns it on; only on a fresh box, to keep that choice.
if [[ ! -e /etc/auszugsdruck/config.yaml ]]; then
	systemctl disable ssh.service 2>/dev/null || true
fi
echo "install.sh: done ($SRC -> $APP)"
name=$(cat /etc/hostname 2>/dev/null || hostname)
echo "install.sh: assistant at http://${name:-auszugsbox}.local (after a reboot if renamed)," \
	"or http://<IP>: $(hostname -I 2>/dev/null || echo '?')"
# The WLAN step and the setup hotspot need a Wi-Fi device managed by NetworkManager
if [[ -d /run/systemd/system ]] &&
	! nmcli -t -f TYPE,STATE device 2>/dev/null |
	awk -F: '$1 == "wifi" && $2 != "unmanaged" {f = 1} END {exit !f}'; then
	echo "install.sh: note: NetworkManager manages no Wi-Fi device here. Setup via LAN works;" \
		"the WLAN step and the setup hotspot need NM-managed Wi-Fi."
fi
