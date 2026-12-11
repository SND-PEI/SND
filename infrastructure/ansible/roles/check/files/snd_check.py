#!/usr/bin/env python3
"""snd-check: is the deployed 5G network working?

Compares the running network with /var/lib/snd/expected.json (written by render())
and prints JSON: {"ok", "checks": [{name, target, passed, detail}], "error_lines"}.
Run as root (reads the journal, runs ping inside the UE namespaces).
Standard library only: runs on a clean Ubuntu.
"""

import argparse
from itertools import zip_longest
import ipaddress
import json
import math
import os
import re
import subprocess
import sys
import time
import traceback

EXPECTED = "/var/lib/snd/expected.json"
# What runs where: one VM has all three; on 3 VMs each checks only its own part.
ROLES = ("core", "gnb", "ue")
ANSI = re.compile(r"\x1b\[[0-9;]*m")
SLICE_LINE = re.compile(r"SUPI\[imsi-(\d+)\] DNN\[([^\]]+)\].*S_NSSAI\[SST:(\d+) SD:0x([0-9a-fA-F]+)\]")
NO_SD = 0xFFFFFF  # what the AMF logs when a slice has no SD


def run(*cmd: str, timeout: float | None = None) -> tuple[int, str]:
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout + p.stderr


def journal(unit: str) -> str:
    """Log lines of the unit's current run only (older runs are ignored)."""
    _, inv = run("systemctl", "show", unit, "-p", "InvocationID", "--value")
    inv = inv.strip()
    if not inv:
        return ""
    _, out = run("journalctl", f"_SYSTEMD_INVOCATION_ID={inv}", "-o", "cat", "--no-pager")
    return ANSI.sub("", out)


class Waiter:
    """Polls until a condition holds; all waits share one time budget."""

    def __init__(self, timeout: float):
        self.deadline = time.monotonic() + timeout

    def until(self, fn):
        while True:
            result = fn()
            if result or time.monotonic() >= self.deadline:
                return result
            time.sleep(1)


def tun_ip(namespace: str, *, timeout: float | None = None) -> str | None:
    args = ("ip", "netns", "exec", namespace, "ip", "-4", "-o", "addr", "show")
    code, out = run(*args, **({"timeout": timeout} if timeout is not None else {}))
    if code != 0:
        return None
    for line in out.splitlines():
        if "uesimtun" in line:
            return line.split()[3].split("/")[0]
    return None


def namespace_for(imsi: str, dnn: str, *, timeout: float | None = None) -> str | None:
    _, out = run("ip", "netns", "list", **({"timeout": timeout} if timeout is not None else {}))
    prefix = f"ueransim-{imsi}-{dnn}-psi"
    for line in out.splitlines():
        name = line.split()[0] if line.strip() else ""
        if name.startswith(prefix):
            return name
    return None


def start_ping(namespace: str, host: str) -> subprocess.Popen | None:
    """Capture only the small numeric summary of an existing connectivity probe."""
    try:
        return subprocess.Popen(
            ["ip", "netns", "exec", namespace, "ping", "-n", "-q", "-c", "3", "-W", "2", host],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            env={**os.environ, "LC_ALL": "C"})
    except OSError:
        return None


def ping_measurements(output: str, returncode: int) -> tuple[str, list[dict]]:
    """Parse LC_ALL=C iputils summary. Execution errors are not 100% measured loss."""
    summary = re.search(r'(\d+) packets transmitted, (\d+) (?:packets )?received,.*?([\d.]+)% packet loss', output)
    if returncode not in (0, 1) or not summary:
        return 'unavailable', []
    tx, rx = int(summary[1]), int(summary[2])
    try:
        loss = float(summary[3])
    except ValueError:
        return 'unavailable', []
    if not 1 <= tx <= 5 or not 0 <= rx <= tx or abs(loss - 100 * (tx-rx)/tx) > .11:
        return 'unavailable', []
    metrics = [dict(name='transmitted', value=tx, unit='count'),
               dict(name='received', value=rx, unit='count'), dict(name='loss', value=loss, unit='percent')]
    rtt = re.search(r'(?:rtt|round-trip) min/avg/max/(?:mdev|stddev) = ([\d.]+)/([\d.]+)/([\d.]+)/[\d.]+ ms', output)
    if rx and rtt:
        try:
            values = [float(rtt[i]) for i in range(1, 4)]
        except ValueError:
            values = []
        if len(values) == 3 and all(math.isfinite(v) for v in values) and values[0] <= values[1] <= values[2]:
            metrics.extend(dict(name=name, value=value, unit='ms')
                           for name, value in zip(('rtt_min', 'rtt_avg', 'rtt_max'), values))
    return 'pass' if rx else 'fail', metrics


def finish_ping(process, timeout=9) -> tuple[bool, list[dict], str]:
    """Keep measured loss separate from unavailable output and execution timeouts."""
    if process is None:
        return False, [], 'could not start ICMP probe; measurements unavailable'
    try:
        output, _ = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        return False, [], 'ICMP probe timed out; measurements unavailable'
    status, measurements = ping_measurements(output, process.returncode)
    if status == 'unavailable':
        return False, [], 'ICMP summary unavailable; no measured packet loss or RTT'
    values = {m['name']: m['value'] for m in measurements}
    detail = f"loss {values['loss']:g}%"
    if 'rtt_avg' in values:
        detail += f"; RTT avg {values['rtt_avg']:g} ms"
    return status == 'pass', measurements, detail


def parse_slices(amf_log: str) -> dict[str, tuple[int, int]]:
    """IMSI -> (SST, SD) from the AMF's session lines; the last line wins."""
    slices = {}
    for m in SLICE_LINE.finditer(amf_log):
        slices[m.group(1)] = (int(m.group(3)), int(m.group(4), 16))
    return slices


def nat_subnets(nft_ruleset: str) -> set[str]:
    """Subnets that have a masquerade rule in `nft list table ip snd_nat` output."""
    found = set()
    for line in nft_ruleset.splitlines():
        m = re.search(r"ip saddr (\S+) .*masquerade", line)
        if m:
            found.add(m.group(1))
    return found


def subscriber_imsis() -> set[str] | None:
    code, out = run("mongosh", "open5gs", "--quiet", "--eval",
                    'JSON.stringify(db.subscribers.distinct("imsi"))')
    if code != 0:
        return None
    try:
        return set(json.loads(out.strip().splitlines()[-1]))
    except (ValueError, IndexError):
        return None


def check(expected: dict, timeout: float, roles=ROLES) -> list[dict]:
    results = []
    wait = Waiter(timeout)

    def add(name, target, passed, detail="", **extra):
        results.append({"name": name, "target": target, "passed": bool(passed), "detail": detail, **extra})

    if "core" in roles:
        # Core programs
        for nf in expected["nfs"]:
            _, state = run("systemctl", "is-active", f"open5gs-{nf}d")
            add("nf_running", nf, state.strip() == "active", state.strip())

        # Subscribers in MongoDB = UEs in the spec
        want = {ue["imsi"] for ue in expected["ues"]}
        have = subscriber_imsis()
        if have is None:
            add("subscribers", None, False, "could not read MongoDB")
        else:
            missing, extra = sorted(want - have), sorted(have - want)
            detail = f"{len(have & want)}/{len(want)} provisioned"
            if missing:
                detail += f"; missing {', '.join(missing)}"
            if extra:
                detail += f"; unexpected {', '.join(extra)}"
            add("subscribers", None, not missing and not extra, detail)

        # Host network: these failures leave no log line anywhere, only the ping fails.
        nat_dnns = {d["name"]: d["subnet"] for ue in expected["ues"] for d in ue["dnns"] if d["nat"]}
        if nat_dnns:
            with open("/proc/sys/net/ipv4/ip_forward") as f:
                on = f.read().strip() == "1"
            add("forwarding", None, on, "IP forwarding on" if on else "IP forwarding is off")

            _, ruleset = run("nft", "list", "table", "ip", "snd_nat")
            have_nat = nat_subnets(ruleset)
            for name, subnet in sorted(nat_dnns.items()):
                ok = subnet in have_nat
                add("nat", name, ok, f"masquerade for {subnet}" if ok else f"no NAT rule for {subnet}")

            ok = run("ping", "-c", "2", "-W", "2", "8.8.8.8")[0] == 0
            add("vm_internet", None, ok, "VM reaches 8.8.8.8" if ok else "the VM itself has no internet")

    if "gnb" in roles:
        # gNB connected to the AMF (one gNB for now: service snd-gnb)
        for gnb in expected["gnbs"]:
            ok = wait.until(lambda: "NG Setup procedure is successful" in journal("snd-gnb"))
            add("gnb_connected", gnb, ok, "NG Setup successful" if ok else "no NG Setup in gNB log")

    if "ue" in roles:
        # Registration per UE
        group_size = {}
        for ue in expected["ues"]:
            group_size[ue["group"]] = group_size.get(ue["group"], 0) + 1

        def registered(ue):
            # nr-ue tags lines with the IMSI only when it runs more than one UE.
            tag = f"[{ue['imsi']}|nas]" if group_size[ue["group"]] > 1 else "[nas]"
            return any(tag in line and "Initial Registration is successful" in line
                       for line in journal(f"snd-ue@{ue['group']}").splitlines())

        for ue in expected["ues"]:
            ok = wait.until(lambda: registered(ue))
            add("ue_registered", ue["imsi"], ok, "" if ok else "no successful registration in UE log")

        # Data connection per UE and DNN
        sessions = []  # (target, dnn, namespace) of every session, pinged below
        for ue in expected["ues"]:
            for dnn in ue["dnns"]:
                target = f"{ue['imsi']}/{dnn['name']}"
                subnet = ipaddress.ip_network(dnn["subnet"])

                def session():
                    ns = namespace_for(ue["imsi"], dnn["name"])
                    ip = tun_ip(ns) if ns else None
                    return (ns, ip) if ip else None

                found = wait.until(session)
                if not found:
                    add("pdu_session", target, False, "no tunnel interface with an IP")
                    add("ping" if dnn["nat"] else "isolated", target, False, "no PDU session")
                    continue
                ns, ip = found
                in_pool = ipaddress.ip_address(ip) in subnet
                add("pdu_session", target, in_pool,
                    ip if in_pool else f"{ip} is outside {dnn['subnet']}")
                sessions.append((target, dnn, ns))

        # Traffic: all pings at once. A failing ping takes ~4 s; one by one, a broken
        # network with many UEs would take minutes (and get_checks would time out).
        pings = []
        owned = []
        try:
            for target, dnn, ns in sessions:
                net = start_ping(ns, "8.8.8.8")
                owned.append(net)
                gw = None if dnn["nat"] else start_ping(ns, dnn["gateway"])
                owned.append(gw)
                pings.append((target, dnn, net, gw))
            for target, dnn, net, gw in pings:
                net_ok, net_metrics, net_detail = finish_ping(net)
                if dnn["nat"]:
                    add("ping", target, net_ok, f"8.8.8.8: {net_detail}")
                else:
                    # No NAT: the gateway answers but the internet must not.
                    gw_ok, gw_metrics, gw_detail = finish_ping(gw)
                    ok = gw_ok and not net_ok and bool(net_metrics)
                    detail = ("gateway reachable, internet blocked" if ok else
                              "gateway unreachable" if not gw_ok else
                              "internet probe unavailable" if not net_metrics else "internet reachable without NAT")
                    add("isolated", target, ok, f"{detail}; gateway {dnn['gateway']}: {gw_detail}; internet 8.8.8.8: {net_detail}")
        finally:
            for process in owned:
                if process is not None and process.poll() is None:
                    process.kill()
                    process.communicate()

        results.extend(check_peers(expected))

    # Slice per UE, from the AMF log (current run only: every deploy restarts the AMF before the UEs).
    # Waits: on 3 VMs this runs while the UEs on the other VM may still be connecting.
    if "core" in roles:
        def all_slices():
            found = parse_slices(journal("open5gs-amfd"))
            return found if all(ue["imsi"] in found for ue in expected["ues"]) else None

        slices = wait.until(all_slices) or parse_slices(journal("open5gs-amfd"))
        for ue in expected["ues"]:
            want_slice = (ue["sst"], int(ue["sd"], 16) if ue["sd"] else NO_SD)
            got = slices.get(ue["imsi"])
            if got is None:
                add("slice", ue["imsi"], False, "no session line in AMF log")
            else:
                sd = "none" if got[1] == NO_SD else f"{got[1]:06x}"
                add("slice", ue["imsi"], got == want_slice, f"SST {got[0]} SD {sd}")

    return results


def check_peers(expected: dict, max_probes: int = 64) -> list[dict]:
    """Test a preselected ring sample per DNN; unselected UEs are not missing.

    Shared deadlines bound discovery and probes. Round-robin scheduling prevents
    one DNN from taking another DNN's sample allocation or all start opportunities.
    Coverage describes this sample, never all-pairs or full-network acceptance.
    """
    results, groups = [], {}
    deadline = time.monotonic() + 12

    def add(name, target, passed, detail, **extra):
        results.append(dict(name=name, target=target, passed=bool(passed), detail=detail, **extra))

    for ue in expected['ues']:
        for dnn in ue['dnns']:
            groups.setdefault(dnn['name'], []).append((ue['imsi'], dnn))
    samples = {name: members[:max_probes] for name, members in groups.items()}
    # Slow discovery commands cannot spend another DNN's time allocation.
    discovery_left = {name: 12 / len(groups) for name in groups}
    sessions = {name: {} for name in groups}
    owners = {name: {} for name in groups}
    candidates = [[(name, imsi, dnn) for imsi, dnn in members] for name, members in samples.items()]
    for row in zip_longest(*candidates):
        for candidate in row:
            if candidate is None:
                continue
            name, imsi, dnn = candidate
            target = f'{imsi}/{name}'
            if time.monotonic() >= deadline or discovery_left[name] <= 0:
                add('ue_peer_discovery', target, False, 'not discovered: time budget used')
                continue
            discovery_start = time.monotonic()
            try:
                ns = namespace_for(imsi, name, timeout=max(.001, min(5, discovery_left[name] / 2)))
                available = discovery_left[name] - (time.monotonic() - discovery_start)
                if available <= 0:
                    add('ue_peer_discovery', target, False, 'not discovered: time budget used')
                    continue
                ip = tun_ip(ns, timeout=max(.001, min(5, available))) if ns else None
                if not ip or ipaddress.ip_address(ip) not in ipaddress.ip_network(dnn['subnet']):
                    add('ue_peer_session', target, False, 'missing session or address outside DNN pool')
                    continue
                if ip in owners[name]:
                    # Neither owner of a duplicate address can be used as evidence.
                    sessions[name].pop(owners[name][ip], None)
                    add('ue_address_unique', target, False, f'duplicate live PDU address {ip} in DNN {name}')
                    continue
                owners[name][ip] = imsi
                sessions[name][imsi] = (ns, ip)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                add('ue_peer_discovery', target, False, 'could not discover live PDU session; availability unknown')
            finally:
                discovery_left[name] -= time.monotonic() - discovery_start
    rings, coverage = {}, {}
    for name, members in samples.items():
        ids = [imsi for imsi, _ in members]
        rings[name] = list(zip(ids, ids[1:] + ids[:1])) if len(ids) > 1 else []
        coverage[name] = dict(total_ues=len(groups[name]), sampled_ues=len(ids),
                              discovered_sessions=len(sessions[name]), expected_probes=len(rings[name]),
                              started_probes=0, completed_probes=0,
                              scope='sample' if len(ids) < len(groups[name]) else 'all_ues_ring')
    running = []
    try:
        schedules = [[(name, source, dest) for source, dest in ring] for name, ring in rings.items()]
        for row in zip_longest(*schedules):
            for pair in row:
                if pair is None:
                    continue
                name, source, dest = pair
                target = f'{source}/{name}->{dest}/{name}'
                if time.monotonic() >= deadline + 10:
                    add('ue_peer_ping', target, False, 'not started: time budget used')
                    continue
                if source not in sessions[name] or dest not in sessions[name]:
                    add('ue_peer_ping', target, False, 'not started: sampled PDU session unavailable')
                    continue
                ns, _ = sessions[name][source]
                _, ip = sessions[name][dest]
                process = start_ping(ns, ip)
                if process is None:
                    add('ue_peer_ping', target, False, 'could not start ICMP probe')
                else:
                    running.append((name, target, ip, process))
                    coverage[name]['started_probes'] += 1
        for name, target, ip, process in running:
            ok, metrics, detail = finish_ping(process, timeout=max(.01, deadline + 10 - time.monotonic()))
            coverage[name]['completed_probes'] += bool(metrics)
            add('ue_peer_ping', target, ok, f'{ip}: {detail}')
    finally:
        for _, _, _, process in running:
            if process.poll() is None:
                process.kill()
                process.communicate()
    for name, counts in coverage.items():
        sample = counts['sampled_ues']
        complete = (counts['discovered_sessions'] == sample and
                    counts['started_probes'] == counts['completed_probes'] == counts['expected_probes'])
        detail = (f"sample {sample}/{counts['total_ues']} UEs; "
                  f"{counts['discovered_sessions']}/{sample} sessions; "
                  f"directed ring: {counts['started_probes']}/{counts['expected_probes']} started, "
                  f"{counts['completed_probes']}/{counts['expected_probes']} measured")
        if counts['total_ues'] == 1:
            detail = 'not applicable: one expected UE; ' + detail
        add('ue_peer_coverage', name, complete, detail, coverage=counts)
    if not groups:
        add('ue_peer_coverage', None, False, 'no expected UE sessions')
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Check the deployed 5G network.")
    parser.add_argument("--expected", default=EXPECTED)
    parser.add_argument("--timeout", type=float, default=60, help="seconds to wait for the network")
    parser.add_argument("--roles", default=",".join(ROLES), help="parts on this VM, e.g. core or gnb,ue")
    args = parser.parse_args()

    if os.geteuid() != 0:
        print("snd-check must run as root", file=sys.stderr)
        return 2

    with open(args.expected) as f:
        expected = json.load(f)

    checks = check(expected, args.timeout, args.roles.split(","))
    ok = all(c["passed"] for c in checks)
    print(json.dumps({"ok": ok, "checks": checks, "error_lines": []}, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        # A crash must not look like "a check failed" (exit 1): exit 2 fails the deploy step.
        traceback.print_exc()
        sys.exit(2)
