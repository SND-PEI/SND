#!/usr/bin/env python3
"""snd-check: is the deployed 5G network working?

Compares the running network with /var/lib/snd/expected.json (written by render())
and prints JSON: {"ok", "checks": [{name, target, passed, detail}], "error_lines"}.
Run as root (reads the journal, runs ping inside the UE namespaces).
Standard library only: runs on a clean Ubuntu.
"""

import argparse
import fcntl
from concurrent.futures import ThreadPoolExecutor
from itertools import zip_longest
import ipaddress
import json
import math
import os
import re
import resource
import socket
import ssl
import subprocess
import sys
import time
import traceback

EXPECTED = "/var/lib/snd/expected.json"
# What runs where: one VM has all three; on 3 VMs each checks only its own part.
ROLES = ("core", "gnb", "ue")
ANSI = re.compile(r"\x1b\[[0-9;]*m")
SLICE_LINE = re.compile(r"SUPI\[imsi-(\d+)\] DNN\[([^\]]+)\].*S_NSSAI\[SST:(\d+) SD:0x([0-9a-fA-F]+)\]")
# What each program logs about a connection of its own: (IMSI, DNN) or, on the UPF, (DNN, IP)
SMF_LINE = re.compile(r"UE SUPI\[imsi-(\d+)\] DNN\[([^\]]+)\] IPv4\[([\d.]+)\]")
PROGRAM_LINES = {"amf": SLICE_LINE, "smf": SMF_LINE,
                 "upf": re.compile(r"APN\[([^\]]+)\] PDN-Type\[\d+\] IPv4\[([\d.]+)\]")}
# UERANSIM lets a bit more than the limit through (10 Mbit/s measured as ~12).
SPEED_MARGIN = 1.3
SPEED_LOCK = "/run/lock/snd-speed.lock"
NAS_TAG = re.compile(r"\[(?:\d+\|)?nas\]")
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


def nf_unit(nf: str) -> str:
    """Core program -> systemd unit. "upf" is the main one, "upf:<name>" an extra one."""
    kind, _, name = nf.partition(":")
    return f"snd-{kind}@{name}" if name else f"open5gs-{kind}d"


def running_for(unit: str) -> float:
    """Seconds since the unit started."""
    _, started = run("systemctl", "show", unit, "-p", "ActiveEnterTimestampMonotonic", "--value")
    return time.monotonic() - int(started) / 1e6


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
        if name.startswith(prefix) and name[len(prefix):].isdigit():
            return name
    return None


def start_ping(namespace: str, host: str, count: int = 3, source: str | None = None) -> subprocess.Popen | None:
    """Capture only the small numeric summary of an existing connectivity probe."""
    try:
        return subprocess.Popen(
            ["ip", "netns", "exec", namespace, "ping", "-n", "-q", "-c", str(count), "-W", "2",
             *(["-I", source] if source else []), host],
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


def parse_slices(amf_log: str) -> dict[tuple[str, str], tuple[int, int]]:
    """(IMSI, DNN) -> (SST, SD) from the AMF's session lines; the last line wins."""
    slices = {}
    for m in SLICE_LINE.finditer(amf_log):
        slices[m.group(1), m.group(2)] = (int(m.group(3)), int(m.group(4), 16))
    return slices


def check_programs(expected: dict, wait) -> list[dict]:
    """With several AMFs, SMFs or UPFs: each connection is on the right one, by the line each program logs about it."""
    results, connections = [], [(ue["imsi"], dnn) for ue in expected["ues"] for dnn in ue["dnns"]]
    for kind, line in PROGRAM_LINES.items():
        programs = [nf for nf in expected["nfs"] if nf.partition(":")[0] == kind]
        if len(programs) < 2:
            continue

        def found():
            """(IMSI, DNN) -> programs that have it. The UPF doesn't know the IMSI: the SMF's line says whose the IP is."""
            owner = {(dnn, ip): imsi for nf in expected["nfs"] if nf.partition(":")[0] == "smf"
                     for imsi, dnn, ip in SMF_LINE.findall(journal(nf_unit(nf)))} if kind == "upf" else {}
            on = {}
            for nf in programs:
                for m in line.finditer(journal(nf_unit(nf))):
                    key = (owner.get(m.groups()), m[1]) if kind == "upf" else (m[1], m[2])
                    on.setdefault(key, set()).add(nf)
            return on

        def all_found():
            on = found()
            return on if all((imsi, dnn["name"]) in on for imsi, dnn in connections) else None

        on = wait.until(all_found) or found()
        for imsi, dnn in connections:
            want = next(nf for nf in dnn["programs"] if nf.partition(":")[0] == kind)
            got = on.get((imsi, dnn["name"]), set())
            results.append({"name": kind, "target": f"{imsi}/{dnn['name']}", "passed": got == {want},
                            "detail": " and ".join(sorted(got)) + ("" if got == {want} else f" instead of {want}")
                            if got else f"in no {kind.upper()} log"})
    return results


def imsis_in_clear(amf_log: str) -> set[str]:
    """IMSIs that UEs sent unencrypted (scheme 0) when they registered."""
    return {"".join(m) for m in re.findall(r"suci-0-(\d+)-(\d+)-\d+-0-0-(\d+)", amf_log)}


def chosen_algorithms(ue_log: list[str]) -> dict[str, str] | None:
    """NAS algorithms of the UE's last security set-up, from its log; None = there was none."""
    found = re.findall(r"Selected integrity\[(\d)\] ciphering\[(\d)\]", "\n".join(ue_log))
    return {"integrity": f"NIA{found[-1][0]}", "ciphering": f"NEA{found[-1][1]}"} if found else None


def t3512(timers: str) -> int | None:
    """Seconds, from `nr-cli <ue> -e timers`; None = the timer isn't running."""
    found = re.search(r"T3512: rem\[\d+\] int\[(\d+)\]", timers)
    return int(found[1]) if found else None


def tls_problem(name: str, ca: str) -> str:
    """Why the core program with this name isn't talking TLS with a certificate of our CA; "" = it is."""
    try:
        context = ssl.create_default_context(cafile=ca)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.set_alpn_protocols(["h2"])
        with socket.create_connection((name, 7777), timeout=3) as plain, context.wrap_socket(plain, server_hostname=name):
            return ""
    except OSError as error:  # ssl's errors too
        return str(error)


def measure_speed(ns: str, host: str, port: int, downlink: bool, mbps: int) -> float | None:
    """Mbit/s received in 3 s of TCP between a UE and this VM, trying to send twice the limit; None = no measurement."""
    server = subprocess.Popen(["timeout", "--kill-after=1", "15", "iperf3", "-s", "-1", "-B", host, "-p", str(port)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        cmd = ["ip", "netns", "exec", ns, "timeout", "8", "iperf3", "-c", host, "-p", str(port), "-J",
               "-t", "3", "-O", "1", "-b", f"{2 * mbps}M", *(["-R"] if downlink else [])]
        for _ in range(10):  # the server takes a moment to listen
            _, out = run(*cmd)
            if "Connection refused" not in out:
                break
            time.sleep(0.2)
        return json.loads(out)["end"]["sum_received"]["bits_per_second"] / 1e6
    except (ValueError, KeyError):
        return None
    finally:
        server.terminate()  # timeout passes it on to iperf3, and kills it 1 s later if it hangs
        server.wait()


def check_speed(limited: list[tuple[str, str, dict]]) -> list[tuple[str, bool, str]]:
    """limited = [(target, namespace, ue)] -> [(target, passed, detail)]. All UEs at once, one direction after the other."""
    if not limited:
        return []
    _, route = run("ip", "-4", "route", "get", "8.8.8.8")
    m = re.search(r"src (\S+)", route)
    if not m:
        return [(target, False, "not measured: this VM has no IP") for target, _, _ in limited]
    host = m.group(1)
    details = {target: [] for target, _, _ in limited}
    # One snd-check at a time: another one running now would use the same ports.
    with open(SPEED_LOCK, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for downlink in (True, False):
            field, label = ("downlink_mbps", "downlink") if downlink else ("uplink_mbps", "uplink")
            with ThreadPoolExecutor(max_workers=len(limited)) as pool:
                runs = [(target, ue[field], pool.submit(measure_speed, ns, host, 47000 + i, downlink, ue[field]))
                        for i, (target, ns, ue) in enumerate(limited) if ue[field]]
            for target, mbps, future in runs:
                got = future.result()
                details[target].append((got is not None and 0 < got <= mbps * SPEED_MARGIN,
                                        f"{label} " + ("not measured" if got is None else f"{got:.1f}") + f" (limit {mbps} Mbit/s)"))
    return [(target, all(ok for ok, _ in d), "; ".join(text for _, text in d)) for target, d in details.items()]


def check_dnn_rules(rules: list[dict], sessions: list[tuple[str, dict, str]]) -> list[dict]:
    """Ping between the first connected UE of each DNN, both ways: must pass or fail as the plan says."""
    first, probes, results = {}, [], []
    for _, dnn, ns in sessions:
        first.setdefault(dnn["name"], (dnn, ns, tun_ip(ns)))
    for rule in rules:
        for source, destination in (rule["dnns"], rule["dnns"][::-1]):
            if source in first and destination in first:  # a DNN without connected UEs can't be tested
                (dnn, ns, _), (other, _, ip) = first[source], first[destination]
                more = {"count": 5} if dnn.get("loss_percent") or other.get("loss_percent") else {}
                probes.append((f"{source}->{destination}", rule["allowed"], ip, start_ping(ns, ip, **more)))
    for target, allowed, ip, probe in probes:
        reached, metrics, detail = finish_ping(probe)
        # blocked = the ping ran and nothing came back, not that it couldn't run
        results.append({"name": "dnn_rule", "target": target, "passed": reached if allowed else bool(metrics) and not reached,
                        "detail": f"must be {'allowed' if allowed else 'blocked'}; {ip}: {detail}"})
    return results


def simulated(qdiscs: str) -> tuple[int, float]:
    """(delay in ms, loss in %) from `tc -j qdisc show dev <tun>`; (0, 0) = none."""
    for q in json.loads(qdiscs or "[]"):
        if q.get("kind") == "netem":
            o = q["options"]
            return round(o.get("delay", {}).get("delay", 0) * 1000), round(o.get("loss-random", {}).get("loss", 0) * 100, 1)
    return 0, 0


def wrong_address(ip: str, dnn: dict) -> str:
    """Why this isn't an address the UE should have on the DNN; "" = it is."""
    address = ipaddress.ip_address(ip)
    if dnn.get("ip"):
        return "" if ip == dnn["ip"] else f"{ip} instead of the fixed IP {dnn['ip']}"
    if address not in ipaddress.ip_network(dnn["subnet"]):
        return f"{ip} is outside {dnn['subnet']}"
    ranges = [[ipaddress.ip_address(end) for end in r.split("-")] for r in dnn.get("ranges", [])]
    if ranges and not any(first <= address <= last for first, last in ranges):
        return f"{ip} is outside {', '.join(dnn['ranges'])}"
    return ""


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


def stored_imeis() -> dict[str, str]:
    """IMSI -> the device identity the core stored when the UE registered."""
    _, out = run("mongosh", "open5gs", "--quiet", "--eval",
                 'JSON.stringify(db.subscribers.find({}, {_id: 0, imsi: 1, imeisv: 1}).toArray())')
    try:
        # an empty list until the UE registers
        return {s["imsi"]: s["imeisv"] for s in json.loads(out.strip().splitlines()[-1]) if s.get("imeisv")}
    except (ValueError, IndexError):
        return {}


def check(expected: dict, timeout: float, roles=ROLES) -> list[dict]:
    results = []
    wait = Waiter(timeout)

    def add(name, target, passed, detail="", **extra):
        results.append({"name": name, "target": target, "passed": bool(passed), "detail": detail, **extra})

    if "core" in roles:
        # Core programs
        for nf in expected["nfs"]:
            _, state = run("systemctl", "is-active", nf_unit(nf))
            add("nf_running", nf, state.strip() == "active", state.strip())

        # TLS between them; it is enough to look at who answers, a program without TLS can't talk to one that has it
        if expected.get("tls"):
            for nf, name in expected["tls"]["names"].items():
                problem = tls_problem(name, expected["tls"]["ca"])
                add("tls", nf, not problem, problem or "TLS with the network's own certificate")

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

        # Simulated delay / loss of each DNN, on its tun; also catches one left by an earlier deploy
        for dnn in {d["name"]: d for ue in expected["ues"] for d in ue["dnns"] if "tun" in d}.values():
            want = (dnn["delay_ms"] or 0, dnn["loss_percent"] or 0)
            _, out = run("tc", "-j", "qdisc", "show", "dev", dnn["tun"])
            got = simulated(out)
            if any(want) or got != want:
                add("delay_loss", dnn["name"], got == want,
                    f"{got[0]} ms, {got[1]:g}% loss" + ("" if got == want else f" instead of {want[0]} ms, {want[1]:g}%"))

    # From here on only the UEs that should get in; the others have their own check
    refused = [ue for ue in expected["ues"] if ue.get("refused")]
    expected = {**expected, "ues": [ue for ue in expected["ues"] if not ue.get("refused")]}

    if "gnb" in roles:
        # Each gNB connected to the AMF
        for gnb in expected["gnbs"]:
            ok = wait.until(lambda: "NG Setup procedure is successful" in journal(f"snd-gnb@{gnb}"))
            add("gnb_connected", gnb, ok, "NG Setup successful" if ok else "no NG Setup in gNB log")

    if "ue" in roles:
        # Registration per UE
        group_size = {}
        for ue in expected["ues"] + refused:
            group_size[ue["group"]] = group_size.get(ue["group"], 0) + 1

        # Log lines of each UE, read once per group. With hundreds of UEs a read takes seconds: one per UE would
        # take the CPU from the network while it starts (the gNB crashed), so the next one waits 5 times as long,
        # but never past the deadline: nobody fails because of an old read.
        logs = {}  # group -> (when to read again, {tag: lines})

        def ue_log(ue):
            group = ue["group"]
            if group not in logs or time.monotonic() >= logs[group][0]:
                start, lines = time.monotonic(), {}
                for line in journal(f"snd-ue@{group}").splitlines():
                    if tag := NAS_TAG.search(line):
                        lines.setdefault(tag[0], []).append(line)
                end = time.monotonic()
                again = end + 5 * (end - start)
                logs[group] = (min(again, wait.deadline) if start < wait.deadline else again, lines)
            # nr-ue tags lines with the IMSI only when it runs more than one UE.
            return logs[group][1].get(f"[{ue['imsi']}|nas]" if group_size[group] > 1 else "[nas]", [])

        def registered(ue):
            return any("Initial Registration is successful" in line for line in ue_log(ue))

        for ue in expected["ues"]:
            ok = wait.until(lambda: registered(ue))
            add("ue_registered", ue["imsi"], ok, "" if ok else "no successful registration in UE log")

        # UEs of an operator the core refuses: they tried, and stayed out for that reason
        for ue in refused:
            ok = wait.until(lambda: any("Registration failed [PLMN_NOT_ALLOWED]" in line for line in ue_log(ue))) and not registered(ue)
            add("ue_refused", ue["imsi"], ok, "refused because of its operator" if ok else
                "registered, but its operator should be refused" if registered(ue) else "no refusal in UE log")

        # Encryption and integrity algorithms the core chose for each UE
        want = expected.get("nas_security")
        if want:
            for ue in expected["ues"]:
                got = chosen_algorithms(ue_log(ue))
                add("nas_security", ue["imsi"], got == want,
                    f"{got['ciphering']}, {got['integrity']}" if got else "no algorithms in UE log")

        # Timer T3512, as the UE received it; the core gives all UEs the same, so one UE per group
        if expected.get("t3512_seconds"):
            for ue in {ue["group"]: ue for ue in reversed(expected["ues"])}.values():
                got = t3512(run("nr-cli", f"imsi-{ue['imsi']}", "-e", "timers")[1])
                # A UERANSIM UE is never idle, so its timer runs once and stops: after that there is nothing to see
                if got is None and running_for(f"snd-ue@{ue['group']}") >= expected["t3512_seconds"]:
                    continue
                add("t3512", ue["imsi"], got == expected["t3512_seconds"], f"{got} s" if got else "the UE has no T3512")

        # Data connection per UE and DNN
        sessions = []  # (target, dnn, namespace) of every session, pinged below
        for ue in expected["ues"]:
            for dnn in ue["dnns"]:
                target = f"{ue['imsi']}/{dnn['name']}"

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
                wrong = wrong_address(ip, dnn)
                add("pdu_session", target, not wrong, wrong or ip)
                sessions.append((target, dnn, ns))

        # Networks behind a UE: from its address there, reach what the UE itself reaches
        behind = [(f"{target}/{network['subnet']}", network["address"], ns, "8.8.8.8" if dnn["nat"] else dnn["gateway"],
                   {"count": 5} if dnn.get("loss_percent") else {})
                  for target, dnn, ns in sessions for network in dnn.get("networks_behind", [])]
        probes = [start_ping(ns, host, source=address, **more) for _, address, ns, host, more in behind]
        for (target, address, _, host, _), probe in zip(behind, probes):
            ok, _, detail = finish_ping(probe)
            add("network_behind", target, ok, f"from {address} to {host}: {detail}")

        # Traffic: all pings at once. A failing ping takes ~4 s; one by one, a broken
        # network with many UEs would take minutes (and get_checks would time out).
        pings = []
        owned = []
        try:
            for target, dnn, ns in sessions:
                more = {"count": 5} if dnn.get("loss_percent") else {}  # simulated loss: more tries, one reply is enough
                net = start_ping(ns, "8.8.8.8", **more)
                owned.append(net)
                gw = None if dnn["nat"] else start_ping(ns, dnn["gateway"], **more)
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

        results.extend(check_dnn_rules(expected.get("dnn_rules", []), sessions))

        # Speed limit: the first connected UE of each limited group, on one connection.
        # Not where delay or loss is simulated: TCP gets too slow there to measure anything.
        limited = {}
        ue_by_imsi = {ue["imsi"]: ue for ue in expected["ues"]}
        for target, dnn, ns in sessions:
            if dnn.get("delay_ms") or dnn.get("loss_percent"):
                continue
            # The server is on this VM; without NAT and without the core here, its answers have no way back to the UE.
            if not dnn["nat"] and "core" not in roles:
                continue
            ue = ue_by_imsi[target.split("/")[0]]
            if ue.get("downlink_mbps") or ue.get("uplink_mbps"):
                limited.setdefault(ue["group"], (target, ns, ue))
        for target, passed, detail in check_speed(list(limited.values())):
            add("speed_limit", target, passed, detail)

        results.extend(check_peers(expected))

    # Slice per connection, from the AMF log (current run only: every deploy restarts the AMF before the UEs).
    # Waits: on 3 VMs this runs while the UEs on the other VM may still be connecting.
    if "core" in roles:
        def amf_log():
            return "\n".join(journal(nf_unit(nf)) for nf in expected["nfs"] if nf.partition(":")[0] == "amf")

        def all_slices():
            found = parse_slices(amf_log())
            return found if all((ue["imsi"], dnn["name"]) in found
                                for ue in expected["ues"] for dnn in ue["dnns"]) else None

        # IMEI of each device, as the core stored it
        devices = {ue["imsi"]: ue["imei_sv"] for ue in expected["ues"] if ue.get("imei_sv")}
        if devices:
            wait.until(lambda: devices.keys() <= stored_imeis().keys())
            stored = stored_imeis()
            for imsi, imei_sv in devices.items():
                got = stored.get(imsi, "none")
                add("imei", imsi, got == imei_sv, f"core stored {got}" + ("" if got == imei_sv else f" instead of {imei_sv}"))

        # Hidden IMSIs: the UE registered in the AMF's current run without ever sending its IMSI in clear
        hidden = [ue["imsi"] for ue in expected["ues"] if ue.get("hide_imsi")]
        if hidden:
            wait.until(lambda: all(f"[imsi-{imsi}] Registration complete" in amf_log() for imsi in hidden))
            log = amf_log()
            clear = imsis_in_clear(log)
            for imsi in hidden:
                done = f"[imsi-{imsi}] Registration complete" in log
                add("imsi_hidden", imsi, done and imsi not in clear,
                    "IMSI sent in clear" if imsi in clear else "IMSI sent encrypted" if done else "no registration in AMF log")

        slices = wait.until(all_slices) or parse_slices(amf_log())
        for ue in expected["ues"]:
            for dnn in ue["dnns"]:
                target = f"{ue['imsi']}/{dnn['name']}"
                want_slice = (dnn["sst"], int(dnn["sd"], 16) if dnn["sd"] else NO_SD)
                got = slices.get((ue["imsi"], dnn["name"]))
                if got is None:
                    add("slice", target, False, "no session line in AMF log")
                else:
                    sd = "none" if got[1] == NO_SD else f"{got[1]:06x}"
                    add("slice", target, got == want_slice, f"SST {got[0]} SD {sd}")

        results += check_programs(expected, wait)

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


def iperf_measurements(raw: dict, protocol: str, direction: str = 'forward') -> list[dict]:
    """Use receiver-side UDP loss/jitter; never turn execution errors into zero throughput."""
    if not isinstance(raw, dict) or raw.get('error'):
        raise ValueError('iperf execution error')
    end = raw['end']
    if raw['start']['test_start']['protocol'] != protocol.upper():
        raise ValueError('wrong iperf protocol')
    if protocol == 'udp' and 'sum_received' not in end:
        local = end['sum']
        remote = raw['server_output_json']['end']['sum']
        sender, receiver = (local, remote) if direction == 'forward' else (remote, local)
        if not isinstance(sender, dict) or not isinstance(receiver, dict) or sender.get('sender') is not True or receiver.get('sender') is not False:
            raise ValueError('UDP receiver statistics unavailable')
    else:
        sender, receiver = end['sum_sent'], end['sum_received']
    if any(not isinstance(total, dict) or type(total.get('seconds')) not in (int, float) or not math.isfinite(total['seconds'])
           or total['seconds'] <= 0 for total in (sender, receiver)):
        raise ValueError('missing measurement duration')
    values = [('sent_bitrate', sender['bits_per_second'], 'bps'),
              ('received_bitrate', receiver['bits_per_second'], 'bps')]
    if protocol == 'tcp':
        if 'retransmits' in sender:
            values.append(('retransmits', sender['retransmits'], 'count'))
    else:
        values.extend((name, receiver[key], unit) for name, key, unit in (
            ('jitter', 'jitter_ms', 'ms'), ('lost_packets', 'lost_packets', 'count'),
            ('packets', 'packets', 'count'), ('loss', 'lost_percent', 'percent')))
    if any(type(value) not in (int, float) or not math.isfinite(value) or value < 0 for _, value, _ in values):
        raise ValueError('invalid iperf measurement')
    metrics = {name: value for name, value, _ in values}
    if any(metrics[name] != int(metrics[name]) for name in ('retransmits', 'packets', 'lost_packets') if name in metrics):
        raise ValueError('invalid integer counter')
    if protocol == 'udp' and (metrics['packets'] <= 0 or metrics['lost_packets'] > metrics['packets']
            or abs(metrics['loss'] - 100*metrics['lost_packets']/metrics['packets']) > .11):
        raise ValueError('invalid UDP counters')
    return [dict(name=name, value=value, unit=unit) for name, value, unit in values]


def iperf_connection_error(error) -> bool:
    """Recognize IECONNECT only, under LC_ALL=C (3.16 and legacy formats).

    Source: esnet/iperf tag 3.16, src/iperf_error.c: IECONNECT and perr.
    Other execution errors, even with the same errno suffix, are unavailable.
    """
    if not isinstance(error, str):
        return False
    message, separator, system_error = error.rpartition(': ')
    return bool(separator) and (
        message == 'unable to connect to server' or
        message.startswith('unable to connect to server - ')
    ) and system_error in (
        'Connection timed out', 'Connection refused',
        'No route to host', 'Network is unreachable')


def iperf_ues(expected, *, dnn, source_imsi, destination_imsi, protocol='tcp', duration=3, bitrate=1000000, streams=1, direction='forward'):
    """One owned, rate-limited session. A VM-wide lock prevents overlapping Diagnosis load."""
    import fcntl
    import secrets
    import signal
    import tempfile

    if (protocol not in ('tcp', 'udp') or direction not in ('forward', 'reverse') or source_imsi == destination_imsi):
        raise ValueError('invalid iperf selection or limits')
    members = {ue['imsi']: item['subnet'] for ue in expected['ues'] for item in ue['dnns'] if item['name'] == dnn}
    if source_imsi not in members or destination_imsi not in members:
        raise ValueError('UE pair does not belong to DNN')
    result = dict(schema_version='1.0', dnn=dnn, source_imsi=source_imsi, destination_imsi=destination_imsi,
                  source_ip=None, destination_ip=None, protocol=protocol, duration=duration, bitrate=bitrate, streams=streams, direction=direction,
                  status='unavailable', detail='iperf execution unavailable', measurements=[])
    # Optional VM module; the repository fallback supports local checker execution.
    # Neither import nor configuration is needed by ordinary deployment checks.
    try:
        try:
            from snd_iperf_limits import limits, validate_load
        except ModuleNotFoundError as error:
            if error.name != 'snd_iperf_limits':
                raise
            from shared.iperf_limits import limits, validate_load
        limits()
    except (ImportError, OSError, ValueError, TypeError):
        result['detail'] = 'iperf safety limits unavailable or invalid'
        return result
    validate_load(duration, bitrate, streams)
    processes = []
    lock = None
    previous_handler = signal.getsignal(signal.SIGTERM)
    def interrupted(signum, frame):
        raise TimeoutError('iperf interrupted')
    signal.signal(signal.SIGTERM, interrupted)
    try:
        lock = open('/run/snd-iperf.lock', 'a')
        with tempfile.TemporaryFile(mode='w+') as client_output:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                result['detail'] = 'another diagnosis iperf session is running'
                return result
            sessions = []
            for imsi in (source_imsi, destination_imsi):
                ns = namespace_for(imsi, dnn)
                address = tun_ip(ns) if ns else None
                if not address or ipaddress.ip_address(address) not in ipaddress.ip_network(members[imsi]):
                    result['detail'] = 'missing or invalid live PDU session'
                    return result
                sessions.append((ns, address))
            (src_ns, src_ip), (dst_ns, dst_ip) = sessions
            if src_ip == dst_ip:
                result['detail'] = 'duplicate live PDU addresses'
                return result
            result.update(source_ip=src_ip, destination_ip=dst_ip)
            for namespace in (src_ns, dst_ns):
                code, _ = run('ip', 'netns', 'exec', namespace, 'iperf3', '--version')
                if code != 0:
                    result['detail'] = 'iperf3 unavailable in a selected namespace'
                    return result
            port = str(49152 + secrets.randbelow(16384))
            # External watchdogs survive SSH loss and bound every process even if Python is killed.
            server = subprocess.Popen(['timeout', '--kill-after=1', str(duration + 20), 'ip', 'netns', 'exec', dst_ns,
                'iperf3', '-s', '-1', '-J', '-B', dst_ip, '-p', port],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, pass_fds=(lock.fileno(),), env={**os.environ, 'LC_ALL': 'C'})
            processes.append(server)
            deadline = time.monotonic() + 2
            ready = False
            while time.monotonic() < deadline:
                if server.poll() is not None:
                    break
                code, listeners = run('ip', 'netns', 'exec', dst_ns, 'ss', '-H', '-ltnp', 'sport', '=', ':' + port)
                # ss reports iperf's PID, a child of the watchdog. Confirm its process group is ours.
                for pid in re.findall(r'pid=(\d+)', listeners):
                    try:
                        if code == 0 and os.getpgid(int(pid)) == server.pid:
                            ready = True
                    except ProcessLookupError:
                        pass
                if ready:
                    break
                time.sleep(.05)
            if not ready:
                result['detail'] = 'owned iperf server unavailable or port collision'
                return result
            command = ['timeout', '--kill-after=1', str(duration + 10), 'ip', 'netns', 'exec', src_ns, 'iperf3',
                       '-c', dst_ip, '-B', src_ip, '-p', port, '-J', '--get-server-output', '-i', '0', '-t', str(duration),
                       '-b', str(bitrate), '-P', str(streams), '--connect-timeout', '2000']
            if direction == 'reverse':
                command.append('-R')
            if protocol == 'udp':
                command.append('-u')
            client = subprocess.Popen(command, stdout=client_output, stderr=subprocess.DEVNULL,
                                      start_new_session=True, pass_fds=(lock.fileno(),), env={**os.environ, 'LC_ALL': 'C'})
            processes.append(client)
            client.wait(timeout=duration + 12)
            client_output.seek(0, 2)
            if client_output.tell() > 16384:
                raise ValueError('iperf output limit exceeded')
            client_output.seek(0)
            raw = json.load(client_output)
            if not isinstance(raw, dict):
                raise ValueError('invalid iperf JSON object')
            if client.returncode != 0 or raw.get('error'):
                # Only a narrow transport error with a still-owned listener and
                # unchanged live sessions is evidence of communication failure.
                error = raw.get('error', '')
                communication_error = client.returncode == 1 and iperf_connection_error(error)
                code, listeners = run('ip', 'netns', 'exec', dst_ns, 'ss', '-H', '-ltnp', 'sport', '=', ':' + port)
                owned = code == 0 and server.poll() is None and any(
                    os.getpgid(int(pid)) == server.pid for pid in re.findall(r'pid=(\d+)', listeners))
                live = all(namespace_for(imsi, dnn) == ns and tun_ip(ns) == address
                           for imsi, (ns, address) in zip((source_imsi, destination_imsi), sessions))
                result.update(status='fail' if communication_error and owned and live else 'unavailable',
                              detail='communication failed between active PDU sessions' if communication_error and owned and live
                              else 'iperf client execution did not produce valid evidence')
                return result
            result['measurements'] = iperf_measurements(raw, protocol, direction)
            result.update(status='pass', detail='iperf measurement completed; no performance threshold configured')
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired, TimeoutError):
        result.update(status='unavailable', detail='iperf unavailable, interrupted or invalid measurement', measurements=[])
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        for process in reversed(processes):
            # Each child has its own new process group; never signal unrelated iperf processes.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
        if lock is not None:
            lock.close()
        signal.signal(signal.SIGTERM, previous_handler)
    return result


def raise_file_limit() -> None:
    """All pings run at once and each holds 2 open files; the usual limit (1024) is short for ~500 UEs."""
    hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
    resource.setrlimit(resource.RLIMIT_NOFILE, (hard, hard))


def main() -> int:
    parser = argparse.ArgumentParser(description="Check the deployed 5G network.")
    parser.add_argument("--expected", default=EXPECTED)
    parser.add_argument("--timeout", type=float, default=60, help="seconds to wait for the network")
    parser.add_argument("--roles", default=",".join(ROLES), help="parts on this VM, e.g. core or gnb,ue")
    parser.add_argument('--iperf-json', action='store_true')
    parser.add_argument('--protocol', choices=['tcp', 'udp'], default='tcp')
    parser.add_argument('--duration', type=int, default=3)
    parser.add_argument('--bitrate', type=int, default=1000000)
    parser.add_argument('--streams', type=int, default=1)
    parser.add_argument('--direction', choices=['forward', 'reverse'], default='forward')
    parser.add_argument('--dnn')
    parser.add_argument('--source-imsi')
    parser.add_argument('--destination-imsi')
    args = parser.parse_args()
    raise_file_limit()

    if os.geteuid() != 0:
        print("snd-check must run as root", file=sys.stderr)
        return 2

    with open(args.expected) as f:
        expected = json.load(f)

    if args.iperf_json:
        report = iperf_ues(expected, dnn=args.dnn, source_imsi=args.source_imsi,
                           destination_imsi=args.destination_imsi, protocol=args.protocol,
                           duration=args.duration, bitrate=args.bitrate, streams=args.streams, direction=args.direction)
        print(json.dumps(report, allow_nan=False))
        return 0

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
