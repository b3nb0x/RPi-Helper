# shellcheck shell=bash
# Hotspot functions, sourced by the root helper (not run directly).
# SPDX-License-Identifier: Apache-2.0
#
# Open network on purpose: the people setting this up are often elderly, and a printed
# WPA2 password is one more thing to get wrong. In the hotspot phase the wizard only
# transmits the home WLAN password (PLAN.md section 8, "WLAN zuerst"), never bank data;
# bank login happens later over the home network. Tradeoff: someone nearby could join
# during the few minutes of setup and read that WLAN password.
#
# Captive portal: ipv4.method shared starts NM's dnsmasq, which also reads
# /etc/NetworkManager/dnsmasq-shared.d/auszugsbox.conf (address=/#/10.42.0.1), so every
# name resolves to the box and phones open the assistant on their own.

# grep without -q: with pipefail, -q can SIGPIPE nmcli and turn a match into failure
HOTSPOT_CON=auszugsbox-setup
HOTSPOT_SSID=Auszugsbox-Setup
# DHCP/DNS firewall rules, next to this file (installed to /usr/local/lib/auszugsdruck)
HOTSPOT_NFT=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/nftables-hotspot.nft

hotspot_active() {
	nmcli -t -f NAME connection show --active | grep -xF "$HOTSPOT_CON" >/dev/null
}

hotspot_ensure() {
	local wifi_if
	nmcli -t -f NAME connection show | grep -xF "$HOTSPOT_CON" >/dev/null && return
	# first Wi-Fi device: wlan0 on the Pi, e.g. wlp2s0 on a PC
	wifi_if=$(nmcli -t -f DEVICE,TYPE device | awk -F: '$2 == "wifi" { print $1; exit }')
	nmcli connection add type wifi ifname "${wifi_if:-wlan0}" con-name "$HOTSPOT_CON" \
		autoconnect no ssid "$HOTSPOT_SSID" \
		802-11-wireless.mode ap 802-11-wireless.band bg \
		ipv4.method shared ipv4.addresses 10.42.0.1/24 ipv6.method disabled >/dev/null
}

# $RUN_DIR/hotspot-active (set by the helper, root-owned dir) tells the assistant
# that the hotspot phase is running
hotspot_on() {
	hotspot_ensure
	# not fatal: without the rules the ports stay closed (clients get no address)
	nft -f "$HOTSPOT_NFT" || echo "hotspot: could not open DHCP/DNS in the firewall" >&2
	hotspot_active || nmcli -w 30 connection up "$HOTSPOT_CON" >/dev/null
	install -d -m 0755 "$RUN_DIR"
	install -m 0644 /dev/null "$RUN_DIR/hotspot-active"
}

hotspot_off() {
	if hotspot_active; then
		nmcli -w 30 connection down "$HOTSPOT_CON" >/dev/null
	fi
	nft flush chain inet filter hotspot 2>/dev/null || true
	rm -f "$RUN_DIR/hotspot-active"
}
