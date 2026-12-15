# Runbook: S1-S3 by hand

> Reference only. SND deploys this automatically (Proxmox template + Ansible in
> `infrastructure/ansible/`); use this page to understand or debug a deployment by hand.

Versions: Ubuntu 24.04 LTS, MongoDB 8.0, Open5GS 2.8.0 (PPA), UERANSIM v3.3.0.
VM: 2 vCPU, 4 GB RAM, 30 GB disk, CPU type `host` (MongoDB needs AVX), user `atnoguser` with SSH key.

## Install

Once per VM template. Paste the `add-apt-repository` line alone: it swallows the lines pasted after it.
```bash
# MongoDB (not in Ubuntu)
sudo apt-get install -y gnupg curl
curl -fsSL https://pgp.mongodb.com/server-8.0.asc | sudo gpg -o /usr/share/keyrings/mongodb-server-8.0.gpg --dearmor
echo "deb [ arch=amd64,arm64 signed-by=/usr/share/keyrings/mongodb-server-8.0.gpg ] https://repo.mongodb.org/apt/ubuntu noble/mongodb-org/8.0 multiverse" | sudo tee /etc/apt/sources.list.d/mongodb-org-8.0.list
sudo apt-get update && sudo apt-get install -y mongodb-org && sudo systemctl enable --now mongod
# Open5GS
sudo add-apt-repository -y ppa:open5gs/latest
sudo apt-get install -y open5gs
sudo apt-mark hold $(dpkg-query -W -f '${Package}\n' 'open5gs*')
# open5gs-dbctl (not in the PPA)
curl -fsSL -o /tmp/open5gs-dbctl https://raw.githubusercontent.com/open5gs/open5gs/v2.8.0/misc/db/open5gs-dbctl
sudo install -m 755 /tmp/open5gs-dbctl /usr/local/bin/open5gs-dbctl
# UERANSIM (~10 min on 2 vCPU)
sudo apt-get install -y make gcc g++ cmake libsctp-dev lksctp-tools iproute2 git
git clone --branch v3.3.0 --depth 1 https://github.com/aligungr/UERANSIM ~/UERANSIM
cd ~/UERANSIM && make -j2
```

## S1

1 gNB, 1 UE, PLMN 001/01, TAC 1, SST 1 (no SD), DNN `internet` on 192.168.100.0/24. Back up each file to `*.orig`
first. Only changed keys are shown.

- `/etc/open5gs/amf.yaml` (`guami`, `tai`, `plmn_support`) and `nrf.yaml` (`serving`): `plmn_id: {mcc: 001, mnc: 01}`.
  TAC 1 and SST 1 are already the defaults.
- `/etc/open5gs/smf.yaml` and `upf.yaml`, first `session` entry (the IPv6 entry stays):
  `{subnet: 192.168.100.0/24, gateway: 192.168.100.1, dnn: internet}`.
- `/etc/systemd/network/99-open5gs.network` (the package creates `ogstun` with networkd):
  `Address=192.168.100.1/24`, and `Destination=192.168.100.0/24` in the IPv4 `[Route]`.
- `~/s1/gnb.yaml` (copy of `~/UERANSIM/config/open5gs-gnb.yaml`): `mcc: '001'`, `mnc: '01'`. AMF 127.0.0.5 and TAC 1
  are already right.
- `~/s1/ue.yaml` (copy of `config/open5gs-ue.yaml`): `supi: 'imsi-001010000000001'`, `mcc: '001'`, `mnc: '01'`,
  `useNamespace: true`, remove `sd: 1` under `default-nssai`. Key, OPc, DNN and SST are already right.
```bash
sudo ip addr flush dev ogstun && sudo networkctl reload && sudo networkctl reconfigure ogstun
echo 'net.ipv4.ip_forward=1' | sudo tee /etc/sysctl.d/99-snd.conf && sudo sysctl -p /etc/sysctl.d/99-snd.conf
sudo iptables -t nat -A POSTROUTING -s 192.168.100.0/24 ! -o ogstun -j MASQUERADE   # lost on reboot
for s in nrf upf smf amf; do sudo systemctl restart open5gs-${s}d; done                 # NRF first
open5gs-dbctl add 001010000000001 465B5CE8B199B49FAA5F0A2EE238A6BC E8ED289DEBA952E4283B54E88E6183CA  # DNN internet, SST 1
cd ~/s1 && nohup ~/UERANSIM/build/nr-gnb -c gnb.yaml > gnb.log 2>&1 < /dev/null &
sudo bash -c 'nohup /home/atnoguser/UERANSIM/build/nr-ue -c /home/atnoguser/s1/ue.yaml > /home/atnoguser/s1/ue.log 2>&1 < /dev/null &'
```

Stop: `sudo pkill -INT -x nr-ue; pkill -INT -x nr-gnb` (the UE deletes its namespaces on exit). Check:
- `gnb.log`: `NG Setup procedure is successful`
- `ue.log`: `Initial Registration is successful`, `PDU Session establishment is successful PSI[1]`,
  `TUN interface[uesimtun0, 192.168.100.x] is up in namespace[ueransim-001010000000001-internet-psi1]`
- `/var/log/open5gs/smf.log`: `UE SUPI[imsi-001010000000001] DNN[internet] IPv4[192.168.100.x]`
- `sudo ip netns exec ueransim-001010000000001-internet-psi1 ping -c 3 8.8.8.8`

## S2

S1 with 10 UEs, IMSIs ...001 to ...010. Same Open5GS and gNB; `~/s2/ue.yaml` = S1 `ue.yaml`. `-n 10` adds 1 to the
IMSI per UE; one namespace per UE; log lines are prefixed `[<imsi>|nas]`.
```bash
for n in $(seq 2 10); do open5gs-dbctl add $(printf '0010100000000%02d' $n) 465B5CE8B199B49FAA5F0A2EE238A6BC E8ED289DEBA952E4283B54E88E6183CA; done
sudo bash -c 'nohup /home/atnoguser/UERANSIM/build/nr-ue -c /home/atnoguser/s2/ue.yaml -n 10 > /home/atnoguser/s2/ue.log 2>&1 < /dev/null &'
```

Check: the S1 UE lines once per IMSI, 10 different IPs (all up in ~1.5 s); ping from every UE:
```bash
for ns in $(ip netns list | awk '/^ueransim-/{print $1}' | sort); do sudo ip netns exec $ns ping -c 3 -W 2 -q 8.8.8.8 >/dev/null && echo "PASS $ns" || echo "FAIL $ns"; done
```

## S3

S1 plus DNN `ims` on 192.168.101.0/24, gateway .1 on `ogstun2`, no NAT. One UE with two sessions.

- `smf.yaml` `session`, after the internet entry: `{subnet: 192.168.101.0/24, gateway: 192.168.101.1, dnn: ims}`.
- `upf.yaml` `session`, same entry plus `dev: ogstun2`.
- New `/etc/systemd/network/99-open5gs-ogstun2.netdev` (`Name=ogstun2`, `Kind=tun`) and `99-open5gs-ogstun2.network`
  (copy of `99-open5gs.network` with `Name=ogstun2`, `Address=192.168.101.1/24`, one route `192.168.101.0/24`).
- `~/s3/ue.yaml` = S1 `ue.yaml` plus a second entry in `sessions`: `{type: 'IPv4', apn: 'ims', slice: {sst: 1}}`.
```bash
for n in $(seq 2 10); do open5gs-dbctl remove $(printf '0010100000000%02d' $n); done   # back to one subscriber
open5gs-dbctl update_apn 001010000000001 ims 0                                           # ims on slice 0 (SST 1)
sudo networkctl reload        # creates ogstun2; can take a few seconds
for s in nrf upf smf amf; do sudo systemctl restart open5gs-${s}d; done
# restart the gNB after the AMF (see Problems), then the UE with ~/s3/ue.yaml
```

Check: two `PDU Session establishment is successful` (PSI[1], PSI[2]); namespaces `...-internet-psi1` with
192.168.100.x and `...-ims-psi2` with 192.168.101.x. Pings (expected: PASS PASS PASS):
```bash
p(){ sudo ip netns exec $(ip netns list | awk -v d="-$1-psi" 'index($1,d){print $1}') ping -c 3 -W 2 -q $2 >/dev/null && echo ok || echo no; }; t(){ r=$(p $1 $2); [ $r = $3 ] && v=PASS || v=FAIL; echo "$v  $1 -> $2 (expect $3, got $r)"; }; t internet 8.8.8.8 ok; t ims 8.8.8.8 no; t ims 192.168.101.1 ok
```

## S4

Two slices: SST 1 (no SD) with DNN `internet` on .100 (IMSIs ...001-002), SST 2 SD 000001 with DNN `urllc` on .101
(...003-004), NAT on both. Starts from S3; each config file backed up to `*.s3`.

- `amf.yaml` `plmn_support.s_nssai`: add `{sst: 2, sd: 000001}`.
- `nssf.yaml` `nsi`: add an entry with the same `uri` and `s_nssai: {sst: 2, sd: 000001}`.
- `smf.yaml`, `upf.yaml`: the .101 entry gets `dnn: urllc` (was `ims`). SMF needs no `info` block.
- `~/s4/gnb.yaml`: `slices` add `{sst: 2, sd: 0x000001}`.
- `~/s4/ue-embb.yaml` = S1 `ue.yaml`. `~/s4/ue-urllc.yaml`: `supi: 'imsi-001010000000003'`, `apn: 'urllc'`, and
  `{sst: 2, sd: 0x000001}` in the session `slice`, `configured-nssai` and `default-nssai`.
```bash
K=465B5CE8B199B49FAA5F0A2EE238A6BC; O=E8ED289DEBA952E4283B54E88E6183CA
open5gs-dbctl remove 001010000000001
for i in 1 2; do open5gs-dbctl add 00101000000000$i $K $O; done
for i in 3 4; do open5gs-dbctl add_ue_with_slice 00101000000000$i $K $O urllc 2 000001; done
sudo iptables -t nat -A POSTROUTING -s 192.168.101.0/24 ! -o ogstun2 -j MASQUERADE
for s in nrf nssf upf smf amf; do sudo systemctl restart open5gs-${s}d; done   # then restart the gNB with ~/s4/gnb.yaml
cd ~/s4 && sudo bash -c 'nohup ../UERANSIM/build/nr-ue -c ue-embb.yaml -n 2 > ue-embb.log 2>&1 < /dev/null & nohup ../UERANSIM/build/nr-ue -c ue-urllc.yaml -n 2 > ue-urllc.log 2>&1 < /dev/null &'
```

Check: 2 registrations and 2 sessions in each UE log; `amf.log` shows `S_NSSAI[SST:1 SD:0xffffff]` for 001-002 and
`S_NSSAI[SST:2 SD:0x1]` for 003-004; IPs .100.x and .101.x. One line per UE:
```bash
for i in 1 2 3 4; do m=00101000000000$i; ns=$(ip netns list | awk -v m="-$m-" 'index($1,m){print $1}'); ip=$(sudo ip netns exec $ns ip -4 -o addr | awk '/uesimtun/{print $4}'); sl=$(sudo grep "SUPI\[imsi-$m\]" /var/log/open5gs/amf.log | tail -1 | grep -o 'SST:[0-9]* SD:[0-9a-fx]*'); sudo ip netns exec $ns ping -c 3 -W 2 -q 8.8.8.8 >/dev/null && r=PASS || r=FAIL; echo "$r $m [$sl] $ip"; done
```

## Problems seen

- `open5gs-dbctl` missing: the PPA does not ship it; install it from the v2.8.0 tag (Install).
- No ping replies without namespaces: the UE IP is local to the host, so traffic out of `ogstun` loops back into the
  UE tunnel. Fix: `useNamespace: true`. A UE run without it leaves an `ip rule` (`from <UE IP>`) to delete by hand.
- After an AMF restart the gNB logs `Association terminated for AMF` and never reconnects. Fix: restart the gNB too.
- UE started right after the gNB: `no cells in coverage` for a few seconds, then it registers. Wait with a timeout.
- Two `nr-ue` processes at once: the second group's tunnels are `uesimtun1`. Ping inside the namespace without `-I`.
