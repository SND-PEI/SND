# Runbook: S1 by hand

Versions: Ubuntu 24.04 LTS, MongoDB 8.0, Open5GS 2.8.0 (PPA), UERANSIM v3.3.0.
VM: 2 vCPU, 4 GB RAM, 30 GB disk, CPU type `host` (MongoDB needs AVX), user `atnoguser` with SSH key.

## Install

Done once per VM template.

MongoDB (Ubuntu does not ship it):

```bash
sudo apt-get install -y gnupg curl
curl -fsSL https://pgp.mongodb.com/server-8.0.asc | sudo gpg -o /usr/share/keyrings/mongodb-server-8.0.gpg --dearmor
echo "deb [ arch=amd64,arm64 signed-by=/usr/share/keyrings/mongodb-server-8.0.gpg ] https://repo.mongodb.org/apt/ubuntu noble/mongodb-org/8.0 multiverse" | sudo tee /etc/apt/sources.list.d/mongodb-org-8.0.list
sudo apt-get update && sudo apt-get install -y mongodb-org
sudo systemctl enable --now mongod
```

Open5GS. Paste the `add-apt-repository` line alone: it swallows the lines pasted after it.

```bash
sudo add-apt-repository -y ppa:open5gs/latest
sudo apt-get install -y open5gs
sudo apt-mark hold $(dpkg-query -W -f '${Package}\n' 'open5gs*')
```

The PPA does not ship `open5gs-dbctl`; take it from the same tag:

```bash
curl -fsSL -o /tmp/open5gs-dbctl https://raw.githubusercontent.com/open5gs/open5gs/v2.8.0/misc/db/open5gs-dbctl
sudo install -m 755 /tmp/open5gs-dbctl /usr/local/bin/open5gs-dbctl
```

UERANSIM (build takes ~10 min on 2 vCPU; `--version` prints `v3.3.0`):

```bash
sudo apt-get install -y make gcc g++ cmake libsctp-dev lksctp-tools iproute2 git
git clone --branch v3.3.0 --depth 1 https://github.com/aligungr/UERANSIM ~/UERANSIM
cd ~/UERANSIM && make -j2
```

## S1

1 gNB, 1 UE, PLMN 001/01, TAC 1, SST 1 (no SD), DNN `internet` on 192.168.100.0/24. Back up each file to `*.orig`
first. Only the changed keys are shown.

`/etc/open5gs/amf.yaml` (in `guami`, `tai` and `plmn_support`; `tac: 1` and `sst: 1` are already the defaults):

```yaml
plmn_id:
  mcc: 001
  mnc: 01
```

`/etc/open5gs/nrf.yaml` (in `serving`): same `plmn_id` as above.

`/etc/open5gs/smf.yaml` and `/etc/open5gs/upf.yaml` (first `session` entry; the IPv6 entry stays):

```yaml
session:
  - subnet: 192.168.100.0/24
    gateway: 192.168.100.1
    dnn: internet
```

`/etc/systemd/network/99-open5gs.network` (the package creates `ogstun` with systemd-networkd):

```ini
[Network]
Address=192.168.100.1/24
[Route]
Destination=192.168.100.0/24
```

`~/s1/gnb.yaml` (copy of `~/UERANSIM/config/open5gs-gnb.yaml`; AMF NGAP address 127.0.0.5 and `tac: 1` are already right):

```yaml
mcc: '001'
mnc: '01'
```

`~/s1/ue.yaml` (copy of `~/UERANSIM/config/open5gs-ue.yaml`; key, OPc, DNN and `sst: 1` are already right):

```yaml
supi: 'imsi-001010000000001'
mcc: '001'
mnc: '01'
useNamespace: true     # UE tunnel in its own network namespace; without it the ping loops (see Problems)
default-nssai:
  - sst: 1             # removed `sd: 1`
```

Networking, NFs, subscriber:

```bash
sudo ip addr flush dev ogstun && sudo networkctl reload && sudo networkctl reconfigure ogstun
echo 'net.ipv4.ip_forward=1' | sudo tee /etc/sysctl.d/99-snd.conf && sudo sysctl -p /etc/sysctl.d/99-snd.conf
sudo iptables -t nat -A POSTROUTING -s 192.168.100.0/24 ! -o ogstun -j MASQUERADE   # not persistent across reboot
for s in nrf upf smf amf; do sudo systemctl restart open5gs-${s}d; done                 # NRF first
open5gs-dbctl add 001010000000001 465B5CE8B199B49FAA5F0A2EE238A6BC E8ED289DEBA952E4283B54E88E6183CA
```

`open5gs-dbctl add` defaults to DNN `internet`, SST 1, OPc. Check with `open5gs-dbctl showfiltered`.

Start gNB, then UE (UE needs root for the TUN device and namespace):

```bash
cd ~/s1
nohup ~/UERANSIM/build/nr-gnb -c gnb.yaml > gnb.log 2>&1 < /dev/null &
sudo bash -c 'nohup /home/atnoguser/UERANSIM/build/nr-ue -c /home/atnoguser/s1/ue.yaml > /home/atnoguser/s1/ue.log 2>&1 < /dev/null &'
```

Stop: `sudo pkill -INT -x nr-ue; pkill -INT -x nr-gnb`. The UE deletes its namespace on exit (`ip netns list` is empty).

### Check

- `gnb.log`: `NG Setup procedure is successful`
- `ue.log`: `Initial Registration is successful`
- `ue.log`: `PDU Session establishment is successful PSI[1]`
- `ue.log`: `TUN interface[uesimtun0, 192.168.100.x] is up in namespace[ueransim-001010000000001-internet-psi1]`
- `/var/log/open5gs/smf.log`: `UE SUPI[imsi-001010000000001] DNN[internet] IPv4[192.168.100.x]`
- Data: `sudo ip netns exec ueransim-001010000000001-internet-psi1 ping -I uesimtun0 -c 3 8.8.8.8`

## S2

S1 with 10 UEs, IMSIs 001010000000001..010. Same Open5GS, networking and gNB (the S1 gNB keeps running).
`~/s2/ue.yaml` is the S1 `ue.yaml` unchanged; `-n 10` adds 1 to the IMSI (and IMEI) per UE, one namespace per UE.

```bash
for n in $(seq 2 10); do open5gs-dbctl add $(printf '0010100000000%02d' $n) 465B5CE8B199B49FAA5F0A2EE238A6BC E8ED289DEBA952E4283B54E88E6183CA; done
sudo bash -c 'nohup /home/atnoguser/UERANSIM/build/nr-ue -c /home/atnoguser/s2/ue.yaml -n 10 > /home/atnoguser/s2/ue.log 2>&1 < /dev/null &'
```

Check: in `ue.log` the three S1 UE lines each appear once per IMSI (lines are prefixed `[<imsi>|nas]`), with 10
different IPs; all 10 were up in ~1.5 s. Data, one line per UE:

```bash
for ns in $(ip netns list | awk '/^ueransim-/{print $1}' | sort); do sudo ip netns exec $ns ping -I uesimtun0 -c 3 -W 2 -q 8.8.8.8 >/dev/null && echo "PASS $ns" || echo "FAIL $ns"; done
```

## Problems seen

- `open5gs-dbctl: command not found`: the PPA does not ship it; install it from the v2.8.0 source tag (Install).
- With gNB, UE and UPF on one host, `ping -I uesimtun0` got no replies: the UE IP is a local host address, so the
  packet leaving `ogstun` is routed back into `uesimtun0` by UERANSIM's `from <UE IP>` rule (a loop). Fix:
  `useNamespace: true` in `ue.yaml`, then ping inside the namespace.
- After that UE stopped without a namespace, its `from 192.168.100.2 lookup rt_uesimtun0` rule stayed behind; removed
  with `sudo ip rule del from 192.168.100.2 lookup rt_uesimtun0`.
