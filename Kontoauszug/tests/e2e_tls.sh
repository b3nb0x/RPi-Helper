#!/usr/bin/env bash
# E2E for HTTPS (needs Docker and network, not in CI):
# 1. Pebble (Let's Encrypt's test CA) + pebble-challtestsrv (DNS) in Docker
# 2. scripts/tls_root.py setup with the real Debian lego in debian:trixie, DNS-01 through
#    lego's exec provider against challtestsrv (test hook, only without root)
# 3. the issued certificate: python -m assistant serves HTTPS, checked with curl against
#    Pebble's root; plain HTTP redirects once a browser came via https://<name>
# Usage: bash tests/e2e_tls.sh <python with the box requirements, e.g. a venv>
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
PY=${1:?python}
NET=ka-tls-e2e
DOMAIN=meier.box.test
work=$(mktemp -d)
cleanup() {
	docker rm -f ka-pebble ka-challtest >/dev/null 2>&1 || true
	docker network rm "$NET" >/dev/null 2>&1 || true
	[[ -n ${app_pid:-} ]] && kill "$app_pid" 2>/dev/null || true
	rm -rf "$work"
}
trap cleanup EXIT
docker network create "$NET" >/dev/null
docker run -d --name ka-challtest --network "$NET" ghcr.io/letsencrypt/pebble-challtestsrv:latest \
	-defaultIPv4 "" -defaultIPv6 "" >/dev/null
docker run -d --name ka-pebble --network "$NET" --network-alias pebble -p 127.0.0.1:15000:15000 -e PEBBLE_VA_NOSLEEP=1 \
	ghcr.io/letsencrypt/pebble:latest -dnsserver ka-challtest:8053 >/dev/null
curl -fsSL https://raw.githubusercontent.com/letsencrypt/pebble/main/test/certs/pebble.minica.pem \
	-o "$work/minica.pem"
cat >"$work/exec.sh" <<'EOF'
#!/bin/sh
# lego exec provider: present|cleanup <fqdn> <value>
case $1 in
present) python3 -c 'import json,sys,urllib.request as u; u.urlopen(u.Request("http://ka-challtest:8055/set-txt", json.dumps({"host": sys.argv[1], "value": sys.argv[2]}).encode()))' "$2" "$3" ;;
cleanup) python3 -c 'import json,sys,urllib.request as u; u.urlopen(u.Request("http://ka-challtest:8055/clear-txt", json.dumps({"host": sys.argv[1]}).encode()))' "$2" ;;
esac
EOF
chmod 0755 "$work/exec.sh"
sleep 2
echo "== lego (Debian trixie) gegen Pebble"
docker run --rm --network "$NET" -v "$REPO":/app:ro -v "$work":/w debian:trixie bash -c '
set -e
export DEBIAN_FRONTEND=noninteractive; apt-get -qq update >/dev/null && apt-get -qq install -y --no-install-recommends lego python3 python3-cryptography python3-yaml ca-certificates >/dev/null
mkdir -p /w/root && chown 1000:1000 /w/root /w
cd /app && printf %s "tok-ABCdef123456" | setpriv --reuid=1000 --regid=1000 --clear-groups env \
  HOME=/w AUSZUGSDRUCK_ROOT=/w/root AUSZUGSDRUCK_LEGO=/usr/bin/lego \
  AUSZUGSDRUCK_TEST_ACME_SERVER=https://pebble:14000/dir AUSZUGSDRUCK_TEST_CA=/w/minica.pem \
  AUSZUGSDRUCK_TEST_RESOLVER=ka-challtest:8053 AUSZUGSDRUCK_TEST_EXEC=/w/exec.sh \
  python3 -I scripts/tls_root.py setup '"$DOMAIN"' exec it@box.test
lego --version | head -1
'
ls -l "$work/root/etc/auszugsdruck-tls/live" "$work/root/etc/auszugsdruck-tls"
stat -c '%a %n' "$work/root/etc/auszugsdruck-tls/privat" "$work/root/etc/auszugsdruck-tls/privat/config.json" \
	"$work/root/etc/auszugsdruck-tls/live/key.pem"
echo "== Zertifikat von Pebble"
curl -fsSk https://127.0.0.1:15000/roots/0 -o "$work/pebble-root.pem"
openssl verify -CAfile "$work/pebble-root.pem" -untrusted "$work/root/etc/auszugsdruck-tls/live/cert.pem" \
	"$work/root/etc/auszugsdruck-tls/live/cert.pem"
openssl x509 -in "$work/root/etc/auszugsdruck-tls/live/cert.pem" -noout -subject -ext subjectAltName -enddate
echo "== Assistent mit HTTPS"
mkdir -p "$work/root/etc/auszugsdruck" "$work/root/var/lib/auszugsdruck"
(cd "$REPO" && AUSZUGSDRUCK_ROOT="$work/root" AUSZUGSDRUCK_PORT=18080 AUSZUGSDRUCK_TLS_PORT=18443 \
	"$PY" -m assistant >"$work/app.log" 2>&1) &
app_pid=$!
for _ in $(seq 50); do curl -s -o /dev/null http://127.0.0.1:18080/ -H "Host: auszugsbox.local" && break; sleep 0.2; done
R=(--resolve "$DOMAIN:18443:127.0.0.1" --cacert "$work/pebble-root.pem")
echo "-- HTTP vor der ersten HTTPS-Nutzung: $(curl -s -o /dev/null -w '%{http_code}' -H 'Host: auszugsbox.local' http://127.0.0.1:18080/)"
echo "-- HTTPS (Zertifikat gegen Pebble-Root geprüft):"
curl -sS "${R[@]}" -o /dev/null -D - "https://$DOMAIN:18443/" | grep -iE '^HTTP|strict-transport'
echo "-- HTTP danach: $(curl -s -o /dev/null -w '%{http_code} %{redirect_url}' -H 'Host: auszugsbox.local' http://127.0.0.1:18080/admin)"
echo "-- POST über HTTP: $(curl -s -o /dev/null -w '%{http_code}' -H 'Host: auszugsbox.local' -d pw=x http://127.0.0.1:18080/admin)"
echo "-- TLS 1.1 abgelehnt: $(curl -s -o /dev/null -w '%{http_code}' --tls-max 1.1 "${R[@]}" "https://$DOMAIN:18443/" || true)"
echo "-- falscher Name: $(curl -s -o /dev/null -w '%{http_code}' --resolve "boese.test:18443:127.0.0.1" --cacert "$work/pebble-root.pem" https://boese.test:18443/ || echo Zertifikatsfehler)"
