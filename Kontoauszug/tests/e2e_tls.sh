#!/usr/bin/env bash
# E2E for HTTPS (needs Docker and network, not in CI):
# 1. Pebble (Let's Encrypt's test CA) + pebble-challtestsrv (DNS) in Docker
# 2. scripts/tls_root.py setup with the real Debian lego in debian:trixie, DNS-01 through
#    lego's exec provider against challtestsrv (test hook, only without root)
# 3. real nginx (Debian trixie) in front with the real site/proxy files (ports 18080/18443,
#    unprivileged): tls_root.py nginx-check writes the 443 block, curl checks the certificate
#    against Pebble's root; the assistant (127.0.0.1:8080) sees https via X-Forwarded-Proto;
#    an HTTPS request without login switches nothing; after the owner's login (simulated:
#    marker file) HTTP redirects; a broken key/cert pair: nginx-check drops 443, nginx starts
#    with port 80 only, the assistant stops redirecting
# Usage: bash tests/e2e_tls.sh <python with the box requirements, e.g. a venv>
set -euo pipefail
fehler=0
erwarte() { # erwarte <muster> <ist> <text>: Bash-Muster gegen den Ist-Wert
	# shellcheck disable=SC2053  # $1 ist bewusst ein Muster
	if [[ $2 == $1 ]]; then echo "ok: $3 ($2)"; else echo "FEHLER: $3: '$2', erwartet '$1'"; fehler=1; fi
}
REPO=$(cd "$(dirname "$0")/.." && pwd)
PY=${1:?python}
NET=ka-tls-e2e
DOMAIN=meier.box.test
work=$(mktemp -d)
cleanup() {
	docker rm -f ka-pebble ka-challtest ka-nginx >/dev/null 2>&1 || true
	docker network rm "$NET" >/dev/null 2>&1 || true
	[[ -n ${app_pid:-} ]] && kill "$app_pid" 2>/dev/null || true
	rm -rf "$work"
}
trap cleanup EXIT
for port in 8080 18080 18443; do  # a leftover assistant would answer with an old certificate
	if (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then echo "Port $port belegt" >&2; exit 1; fi
done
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
	"$work/root/etc/auszugsdruck-tls/live/pair.pem"
echo "== Zertifikat von Pebble"
curl -fsSk https://127.0.0.1:15000/roots/0 -o "$work/pebble-root.pem"
openssl verify -CAfile "$work/pebble-root.pem" -untrusted "$work/root/etc/auszugsdruck-tls/live/cert.pem" \
	"$work/root/etc/auszugsdruck-tls/live/cert.pem"
openssl x509 -in "$work/root/etc/auszugsdruck-tls/live/cert.pem" -noout -subject -ext subjectAltName -enddate
echo "== Assistent (127.0.0.1:8080) und nginx davor"
mkdir -p "$work/root/etc/auszugsdruck" "$work/root/var/lib/auszugsdruck" "$work/nginx/tmp"
(cd "$REPO" && AUSZUGSDRUCK_ROOT="$work/root" AUSZUGSDRUCK_TLS_PORT=18443 \
	exec "$PY" -m assistant >"$work/app.log" 2>&1) &
app_pid=$!
# echte Site-Datei, nur Ports und Pfade für einen Lauf ohne root
sed -e 's/listen 80 /listen 18080 /; s/listen \[::\]:80 /listen [::]:18080 /' \
	-e "s#/etc/nginx/auszugsdruck/#$work/root/etc/nginx/auszugsdruck/#" \
	"$REPO/scripts/nginx/auszugsdruck.conf" >"$work/nginx/site.conf"
cat >"$work/nginx/nginx.conf" <<EOF
pid $work/nginx/nginx.pid;
error_log $work/nginx/error.log;
events {}
http {
    access_log off;
    client_body_temp_path $work/nginx/tmp/body;
    proxy_temp_path $work/nginx/tmp/proxy;
    fastcgi_temp_path $work/nginx/tmp/fcgi;
    uwsgi_temp_path $work/nginx/tmp/uwsgi;
    scgi_temp_path $work/nginx/tmp/scgi;
    include $work/nginx/site.conf;
}
EOF
NG="nginx -p $work/nginx -c $work/nginx/nginx.conf"
docker run -d --name ka-nginx --network host -v "$REPO":/app:ro -v "$work":"$work" debian:trixie sleep infinity >/dev/null
docker exec ka-nginx bash -c "export DEBIAN_FRONTEND=noninteractive; apt-get -qq update >/dev/null &&
	apt-get -qq install -y --no-install-recommends nginx python3 python3-cryptography python3-yaml >/dev/null &&
	install -D -m 0644 /app/scripts/nginx/proxy.conf /etc/nginx/snippets/auszugsdruck-proxy.conf && nginx -v"
as1000() { docker exec -u 1000:1000 -w /app -e AUSZUGSDRUCK_ROOT="$work/root" -e AUSZUGSDRUCK_TEST_NGINX_CMD="$NG" \
	-e AUSZUGSDRUCK_TEST_TLS_PORT=18443 ka-nginx "$@"; }
as1000 python3 -I scripts/tls_root.py nginx-check # wie ExecStartPre im Drop-in
as1000 $NG
for _ in $(seq 50); do curl -s -o /dev/null http://127.0.0.1:18080/ -H "Host: auszugsbox.local" && break; sleep 0.2; done
R=(--resolve "$DOMAIN:18443:127.0.0.1" --cacert "$work/pebble-root.pem")
H=(-s -o /dev/null -w '%{http_code} %{redirect_url}')
erwarte "127.0.0.1:8080" "$(ss -ltn | awk '$4 ~ /:8080$/ {print $4}' | sort -u)" "Assistent nur lokal"
erwarte 1 "$(grep -c 'listen 18443 ssl' "$work/root/etc/nginx/auszugsdruck/https.conf")" "443-Block geschrieben"
erwarte "409 " "$(curl "${H[@]}" -H 'Host: auszugsbox.local' http://127.0.0.1:18080/admin)" "HTTP über nginx erreicht den Assistenten"
echo "-- HTTPS über nginx (Zertifikat gegen Pebble-Root geprüft, HSTS vom Assistenten):"
hdr=$(curl -sS "${R[@]}" -o /dev/null -D - "https://$DOMAIN:18443/" | tr -d '\r')
erwarte "*strict-transport-security: max-age=31536000*" "$(tr '\n' ' ' <<<"$hdr")" "HTTPS über nginx mit HSTS"
erwarte "409 " "$(curl "${H[@]}" -H 'Host: auszugsbox.local' http://127.0.0.1:18080/admin)" "HTTPS ohne Anmeldung schaltet nichts um"
echo "$DOMAIN" >"$work/root/var/lib/auszugsdruck/tls-verified" # = Anmeldung des Besitzers über https
sleep 11                                                        # Statuscache
erwarte "302 https://$DOMAIN/admin" "$(curl "${H[@]}" -H "Host: $DOMAIN" http://127.0.0.1:18080/admin)" "HTTP auf den Namen leitet um"
erwarte "200 " "$(curl "${H[@]}" -H 'Host: auszugsbox.local' http://127.0.0.1:18080/admin)" "auszugsbox.local: Hinweisseite"
erwarte 403 "$(curl -s -o /dev/null -w '%{http_code}' -H 'Host: auszugsbox.local' -d pw=x http://127.0.0.1:18080/admin)" "POST über HTTP abgelehnt"
erwarte "302 https://$DOMAIN/admin" "$(curl "${H[@]}" -H "Host: $DOMAIN" -H 'X-Forwarded-Proto: https' http://127.0.0.1:18080/admin)" "gefälschtes X-Forwarded-Proto wirkungslos"
erwarte 000 "$(curl -s -o /dev/null -w '%{http_code}' --tls-max 1.1 "${R[@]}" "https://$DOMAIN:18443/" || true)" "TLS 1.1 abgelehnt"
echo "-- falscher Name: $(curl -s -o /dev/null -w '%{http_code}' --resolve "boese.test:18443:127.0.0.1" --cacert "$work/pebble-root.pem" https://boese.test:18443/ || echo Zertifikatsfehler)"
echo "== kaputtes Paar (fremder Schlüssel): nginx startet ohne 443, keine Umleitung"
as1000 $NG -s quit
sleep 1
openssl ecparam -name prime256v1 -genkey -noout 2>/dev/null >"$work/fremd.key"
cat "$work/fremd.key" "$work/root/etc/auszugsdruck-tls/live/cert.pem" >"$work/root/etc/auszugsdruck-tls/live/pair.pem"
as1000 python3 -I scripts/tls_root.py nginx-check
erwarte 0 "$(find "$work/root/etc/nginx/auszugsdruck/" -type f | wc -l)" "kaputtes Paar: 443-Block entfernt"
erwarte "*[emerg]*" "$(cat "$work/root/etc/auszugsdruck-tls/live/down")" "Grund in live/down"
as1000 $NG
sleep 11
erwarte "409 " "$(curl "${H[@]}" -H "Host: $DOMAIN" http://127.0.0.1:18080/admin)" "ohne 443 keine Umleitung"
erwarte "000*" "$(curl -s -o /dev/null -w '%{http_code}' -k "https://127.0.0.1:18443/" || true)" "443 geschlossen"
exit "$fehler"
