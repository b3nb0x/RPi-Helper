"""Setup ports (DHCP/DNS) open only while the hotspot runs; wired profile on the Pi only."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
BASE = (SCRIPTS / "nftables.conf").read_text()
HOT = (SCRIPTS / "nftables-hotspot.nft").read_text()
INSTALL = (SCRIPTS / "install.sh").read_text()


def rules(text):
    return "\n".join(line.split("#")[0] for line in text.splitlines())


def test_base_ruleset_has_no_setup_ports():
    base = rules(BASE)
    assert not re.search(r"\b(67|53)\b", base)
    assert "wl*" not in base and "reject" not in base
    # the hotspot chain is jumped to last: web UI/SSH accepts come first, the policy drops after
    inp = base.split("chain input", 1)[1].split("chain hotspot", 1)[0]
    assert inp.index("tcp dport { 22, 80, 443 }") < inp.index("jump hotspot")
    assert re.search(r"chain hotspot \{\s*\}", base)  # empty by default


def test_hotspot_file_refills_the_base_chain():
    hot = rules(HOT)
    assert "flush chain inet filter hotspot" in hot
    assert "udp dport 67 accept" in hot and "th dport 53 accept" in hot
    assert "table inet filter" in hot and "flush ruleset" not in hot


def test_install_ships_hotspot_rules_next_to_hotspot_sh():
    assert '"$APP/scripts/nftables-hotspot.nft" "$LIB/nftables-hotspot.nft"' in INSTALL
    assert '"$APP/scripts/hotspot.sh" "$LIB/hotspot.sh"' in INSTALL


@pytest.mark.skipif(not shutil.which("nft", path="/usr/sbin:/sbin:/usr/bin")
                    or not shutil.which("unshare"), reason="nft/unshare missing")
def test_rulesets_load_in_a_private_netns():
    nft = shutil.which("nft", path="/usr/sbin:/sbin:/usr/bin")
    sh = (f"{nft} -f {SCRIPTS}/nftables.conf && {nft} -f {SCRIPTS}/nftables-hotspot.nft && "
          f"{nft} list chain inet filter hotspot && {nft} flush chain inet filter hotspot && "
          f"{nft} list chain inet filter hotspot")
    r = subprocess.run(["unshare", "-rn", "bash", "-c", sh], capture_output=True, text=True)
    if r.returncode and "Operation not permitted" in r.stderr + r.stdout:
        pytest.skip("user namespaces not allowed here")
    assert r.returncode == 0, r.stderr
    filled, empty = r.stdout.split("table inet filter", 2)[1:]
    assert "dport 67 accept" in filled and "dport 67" not in empty


@pytest.fixture
def hotspot(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "log"
    for name in ("nmcli", "nft"):
        (bin_dir / name).write_text(f'#!/bin/bash\necho "{name} $*" >>"$LOG"\n'
                                    '[[ $1 != -t || -z ${ACTIVE:-} ]] || echo auszugsbox-setup\n')
        (bin_dir / name).chmod(0o755)

    def run(func, **extra):
        log.unlink(missing_ok=True)
        r = subprocess.run(["bash", "-c", f'set -euo pipefail; . "$1"; {func}', "_",
                            str(SCRIPTS / "hotspot.sh")], capture_output=True, text=True,
                           env={"PATH": f"{bin_dir}:/usr/bin:/bin", "LOG": str(log),
                                "RUN_DIR": str(tmp_path / "run"), **extra})
        assert r.returncode == 0, r.stderr
        return log.read_text()

    return run


def test_hotspot_on_opens_and_off_closes_ports(hotspot):
    on = hotspot("hotspot_on")
    assert f"nft -f {SCRIPTS}/nftables-hotspot.nft" in on
    assert on.index("nft -f") < on.index("connection up")  # ports open before clients come
    off = hotspot("hotspot_off", ACTIVE="1")
    assert "nft flush chain inet filter hotspot" in off and "connection down" in off
    # also closes when NM no longer lists the hotspot (crash, manual nmcli down)
    assert "nft flush chain inet filter hotspot" in hotspot("hotspot_off")


def test_wired_profile_only_on_pi_os():
    block = INSTALL.split("KABEL=", 1)[1].split("\nfi\n", 1)[0]
    assert "[[ -e /etc/rpi-issue ]] || is_pi" in block  # chroot build: no device tree
    for line in ("type=ethernet", "autoconnect=true", "method=auto", "route-metric=100"):
        assert f"'{line}'" in block
    assert "umask 077" in block  # NM ignores keyfiles readable by others
    assert "/etc/NetworkManager/system-connections/kabel.nmconnection" in INSTALL


def test_wifi_only_conf_never_on_pi_image():
    # written only in the apt branch; the image build runs install.sh with AUSZUGSDRUCK_NO_APT=1
    apt = INSTALL.split('if [[ ${AUSZUGSDRUCK_NO_APT:-0} != 1 ]]; then', 1)[1].split("\nfi\n", 1)[0]
    assert "90-auszugsdruck-wifi-only.conf" in apt
    assert INSTALL.count("90-auszugsdruck-wifi-only.conf") == 1
    stage = (SCRIPTS.parent / "build/stage-auszugsdruck/00-auszugsdruck/01-run.sh").read_text()
    assert "AUSZUGSDRUCK_NO_APT=1 bash /tmp/auszugsdruck-src/scripts/install.sh" in stage
