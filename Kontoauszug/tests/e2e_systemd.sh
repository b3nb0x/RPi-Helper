#!/usr/bin/env bash
# E2E (Docker + Netz, nicht in der CI): Kontoauszug unter echtem systemd (Debian trixie, systemd als PID 1, privilegierter Container):
# install.sh wie auf der Box, dann nginx + Assistent als Units, Fehlerfälle des Zertifikats.
set -uo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
fehler=0
erwarte() { # shellcheck disable=SC2053
	if [[ $2 == $1 ]]; then echo "ok: $3 ($2)"; else echo "FEHLER: $3: '$2', erwartet '$1'"; fehler=1; fi
}
d=$(mktemp -d)
cat >"$d/Dockerfile" <<'EOF'
FROM debian:trixie
RUN apt-get -qq update && DEBIAN_FRONTEND=noninteractive apt-get -qq install -y --no-install-recommends \
    systemd systemd-sysv dbus curl ca-certificates openssl iproute2 >/dev/null && rm -rf /var/lib/apt/lists/*
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
EOF
docker build -q -t ka-systemd "$d" >/dev/null || exit 1
docker rm -f ka-sysd >/dev/null 2>&1
docker run -d --name ka-sysd --privileged --cgroupns=host -v /sys/fs/cgroup:/sys/fs/cgroup:rw \
	-v "$REPO":/src:ro ka-systemd >/dev/null
trap 'docker rm -f ka-sysd >/dev/null 2>&1; rm -rf "$d"' EXIT
x() { docker exec ka-sysd bash -c "$1"; }
for _ in $(seq 30); do [[ $(x 'systemctl is-system-running 2>/dev/null') =~ running|degraded ]] && break; sleep 1; done
echo "== install.sh (wie auf der Box)"
x 'cp -a /src /root/kontoauszug && chown -R root:root /root/kontoauszug && bash /root/kontoauszug/scripts/install.sh /root/kontoauszug' \
	>"$d/install.log" 2>&1
erwarte 0 "$?" "install.sh"
tail -3 "$d/install.log"
x 'systemctl daemon-reload; systemctl start nginx.service auszugsdruck-assistant.service; sleep 3'
erwarte active "$(x 'systemctl is-active nginx.service')" "nginx läuft"
erwarte active "$(x 'systemctl is-active auszugsdruck-assistant.service')" "Assistent läuft"
erwarte "127.0.0.1:8080" "$(x "ss -ltn | awk '\$4 ~ /:8080\$/ {print \$4}'")" "Assistent nur lokal"
erwarte "*0.0.0.0:80*" "$(x "ss -ltn | awk '{print \$4}' | tr '\n' ' '")" "nginx auf Port 80"
erwarte "[23]0[0-9]" "$(x "curl -s -o /dev/null -w '%{http_code}' -H 'Host: auszugsbox.local' http://127.0.0.1/")" "Port 80 erreicht den Assistenten"
erwarte "*ExecStartPre=-/usr/local/lib/auszugsdruck/helper tls-nginx-check*" "$(x 'systemctl cat nginx.service' | tr '\n' ' ')" "Drop-in aktiv"

echo "== gültiges Zertifikat: nginx-Neustart schaltet 443 frei"
x 'mkdir -p /etc/auszugsdruck-tls/live && cd /etc/auszugsdruck-tls/live &&
   openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 30 -subj /CN=meier.dedyn.io \
     -addext subjectAltName=DNS:meier.dedyn.io -keyout k.pem -out cert.pem 2>/dev/null &&
   cat k.pem cert.pem > pair.pem && rm k.pem && chmod 600 pair.pem &&
   echo "{\"domain\": \"meier.dedyn.io\", \"provider\": \"desec\", \"last_error\": \"\"}" > state.json'
x 'systemctl restart nginx.service; sleep 2'
erwarte active "$(x 'systemctl is-active nginx.service')" "nginx läuft mit 443"
erwarte 1 "$(x 'ls /etc/nginx/auszugsdruck/ | grep -c https.conf')" "443-Block geschrieben (ExecStartPre)"
erwarte "*strict-transport-security*" "$(x "curl -sk -o /dev/null -D - --resolve meier.dedyn.io:443:127.0.0.1 https://meier.dedyn.io/" | tr 'A-Z\r' 'a-z ')" "HTTPS über nginx, Assistent sieht https"

echo "== fremder Schlüssel: nginx startet trotzdem, nur ohne 443"
x 'cd /etc/auszugsdruck-tls/live && openssl ecparam -name prime256v1 -genkey -noout > f.pem 2>/dev/null && cat f.pem cert.pem > pair.pem && rm f.pem'
x 'systemctl restart nginx.service; sleep 2'
erwarte active "$(x 'systemctl is-active nginx.service')" "nginx läuft trotz kaputtem Paar"
erwarte 0 "$(x 'ls /etc/nginx/auszugsdruck/ | wc -l')" "443-Block entfernt"
erwarte "*[emerg]*" "$(x 'cat /etc/auszugsdruck-tls/live/down')" "Grund in live/down"
erwarte "[23]0[0-9]" "$(x "curl -s -o /dev/null -w '%{http_code}' -H 'Host: auszugsbox.local' http://127.0.0.1/")" "Port 80 weiter erreichbar"
erwarte 000 "$(x "curl -sk -o /dev/null -w '%{http_code}' https://127.0.0.1/" || true)" "443 geschlossen"

echo "== Helfer kaputt: nginx startet trotzdem (ExecStartPre=-)"
x 'chmod -x /usr/local/lib/auszugsdruck/helper; systemctl restart nginx.service; sleep 1'
erwarte active "$(x 'systemctl is-active nginx.service')" "nginx läuft ohne Helfer"
erwarte "[23]0[0-9]" "$(x "curl -s -o /dev/null -w '%{http_code}' -H 'Host: auszugsbox.local' http://127.0.0.1/")" "Port 80 ohne Helfer"
x 'chmod +x /usr/local/lib/auszugsdruck/helper'

echo "== nginx scheitert am Start (kaputte Konfiguration): OnFailure-Fallback übernimmt Port 80"
x 'echo "kaputt;" > /etc/nginx/conf.d/kaputt.conf; systemctl restart nginx.service; sleep 4'
erwarte failed "$(x 'systemctl is-active nginx.service')" "nginx startet nicht"
erwarte "[23]0[0-9]" "$(x "curl -s -o /dev/null -w '%{http_code}' -H 'Host: auszugsbox.local' http://127.0.0.1/")" "Fallback: Assistent auf Port 80"
erwarte disabled "$(x 'systemctl is-enabled nginx.service')" "nginx beim nächsten Booten aus"
erwarte "*0.0.0.0:80*" "$(x "ss -ltnp | grep python | awk '{print \$4}' | tr '\n' ' '")" "Port 80 gehört dem Assistenten"
x 'rm -f /etc/nginx/conf.d/kaputt.conf /etc/systemd/system/auszugsdruck-assistant.service.d/ohne-nginx.conf; systemctl enable nginx.service 2>/dev/null; systemctl daemon-reload; systemctl restart auszugsdruck-assistant.service; systemctl reset-failed nginx.service; systemctl start nginx.service; sleep 3'
erwarte active "$(x 'systemctl is-active nginx.service')" "nginx wieder da"
echo "== Assistent ohne nginx-Drop-in (Fallback): eigener Port 80"
x 'install -D -m 0644 /opt/auszugsdruck/app/scripts/nginx/ohne-nginx.conf /etc/systemd/system/auszugsdruck-assistant.service.d/ohne-nginx.conf &&
   systemctl stop nginx.service && systemctl daemon-reload && systemctl restart auszugsdruck-assistant.service; sleep 3'
erwarte "[23]0[0-9]" "$(x "curl -s -o /dev/null -w '%{http_code}' -H 'Host: auszugsbox.local' http://127.0.0.1/")" "Fallback: Assistent selbst auf Port 80"
exit "$fehler"
