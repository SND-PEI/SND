# Runbook: S1 by hand

Every command used to bring up S1 (1 gNB, 1 UE, internet) by hand on one VM.
The automated pipeline does the same steps.

Versions: Ubuntu 24.04 LTS, MongoDB 8.0, Open5GS 2.8.0, UERANSIM 3.3.0.

## VM

Ubuntu 24.04, 2 vCPU, 4 GB RAM, 30 GB disk, CPU type `host` (MongoDB needs AVX).
User `atnoguser` with SSH key access.

## 1. MongoDB

Open5GS stores the subscribers in MongoDB. Ubuntu does not ship it, so add MongoDB's own repository.

```bash
sudo apt-get install -y gnupg curl
curl -fsSL https://pgp.mongodb.com/server-8.0.asc | sudo gpg -o /usr/share/keyrings/mongodb-server-8.0.gpg --dearmor
echo "deb [ arch=amd64,arm64 signed-by=/usr/share/keyrings/mongodb-server-8.0.gpg ] https://repo.mongodb.org/apt/ubuntu noble/mongodb-org/8.0 multiverse" | sudo tee /etc/apt/sources.list.d/mongodb-org-8.0.list
sudo apt-get update
sudo apt-get install -y mongodb-org
sudo systemctl enable --now mongod
```

Check: `systemctl is-active mongod` prints `active`.

## 2. Open5GS

Install from the Open5GS PPA. Paste one line at a time: `add-apt-repository` reads the keyboard and swallows the
lines pasted after it.

```bash
sudo add-apt-repository -y ppa:open5gs/latest
sudo apt-get install -y open5gs
```

Freeze every Open5GS package so `apt upgrade` can't move past the pinned version:

```bash
sudo apt-mark hold $(dpkg-query -W -f '${Package}\n' 'open5gs*')
```

Check: `dpkg -l open5gs | tail -1` shows `2.8.0~noble5`, and `systemctl list-units 'open5gs-*'` lists 17 services,
all `active running`. Each NF is a systemd service (`open5gs-amfd`, `open5gs-smfd`, ...), configs in `/etc/open5gs/`,
logs in `/var/log/open5gs/`.
