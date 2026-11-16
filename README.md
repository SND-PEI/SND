# SND

## Configuração da Infraestrutura Proxmox — MVP

As configurações fixas da infraestrutura para o MVP são:

- **Node:** `flux-node5`
- **Template:** Ubuntu 24.04 sem GUI
- **Resource Pool:** `pei-smart-networks`
- **Storage principal:** `performance`

Todas as VMs utilizarão o mesmo template base. O Planner será responsável por
planear os recursos necessários, a quantidade de VMs e a distribuição dos
serviços pelas VMs, respeitando estas configurações.
