# SND 5G core, registration and session symptoms

## Core service failure and control-plane dependencies

AMF handles access/mobility and NAS registration; SMF manages sessions and controls
the UPF over N4/PFCP; UPF carries user traffic. NRF provides NF discovery, AUSF
participates in authentication, UDM/UDR supply subscriber data, and PCF/NSSF provide
policy/slice-related functions when configured. SND's expected NF list determines
which services are checked; a running process is not proof of a working dependency.

For `nf_running=false`, inspect bounded logs from that NF and the first dependent
component at the same time. A stopped AMF can accompany missing NG Setup and UE
registration; failed user traffic alone does not identify AMF. NRF discovery errors
and a local process exit are different observations. The Open5GS AMF state machine
connects NAS handling with authentication/session/discovery handlers; correlate
actual messages, rather than assuming every NF failure has the same downstream effect.
Sources: [Open5GS v2.8.0 AMF code](https://github.com/open5gs/open5gs/blob/v2.8.0/src/amf/gmm-sm.c),
[SND checker](../../../infrastructure/ansible/roles/check/files/snd_check.py).

## UE not registered, authentication and subscriber mismatches

`ue_registered=false` means the expected success marker was not found in the current
UE unit log; it does not distinguish an absent UE process, unreachable gNB, NGAP
failure, rejected identity or authentication mismatch. Combine `gnb_connected`,
`subscribers`, AMF/AUSF/UDM logs and the relevant `ue:<group>` log. Never transmit
subscriber keys or authentication secrets as RAG queries.

Illustrative interpretation: missing expected subscriber plus a matching rejection
in UE/AMF logs supports a subscription-related hypothesis. A rejection code by
itself does not prove which database field is wrong. Mario reported a rejection
marker in earlier break tests in [#101](https://github.com/SND-PEI/SND/pull/101#issuecomment-7547649257);
the nine raw experiments are not included here and are not recreated or generalized
into a guaranteed signature. Journal absence can be timing, window or collection loss.
[UERANSIM usage](https://github.com/aligungr/UERANSIM/wiki/Usage) distinguishes
registration and later PDU-session setup; the two stages must be assessed separately.

## Missing PDU session, DNN and slice correlation

`pdu_session=false` records a missing tunnel/address or an address outside the
requested DNN pool. `slice=false` records absent or mismatched AMF session SST/SD.
Registration can succeed while session establishment fails. Correlate SMF/AMF
session messages, subscription DNN/slice expectations, UPF session state and the
actual UE namespace/tunnel. A missing tunnel alone does not establish a PFCP fault.

An SMF-to-UPF problem is plausible only with corresponding session-control evidence;
DNN subscription rejection is a different hypothesis. The SMF implementation
contains session establishment and failure branches, not one universal error:
[Open5GS v2.8.0 SMF state machine](https://github.com/open5gs/open5gs/blob/v2.8.0/src/smf/gsm-sm.c).
Illustrative SND interpretation: successful registration, missing tunnel and an
explicit session rejection support investigating the session, not claiming the
whole registration path failed. Numeric NAS causes require the matching protocol
and version; a complete 3GPP cause-code mapping was not verified for this document.

## Forwarding, NAT and Internet reachability without application errors

If `forwarding=false`, the checker directly observed IPv4 forwarding disabled.
If `nat=false`, it did not find the expected DNN masquerade subnet. Neither needs
an Open5GS error log. The Linux `ip_forward` variable controls inter-interface
forwarding; it does not certify routes, filtering or return paths.
[Kernel IP sysctl documentation](https://docs.kernel.org/networking/ip-sysctl.html).

Interpretation example (illustrative): healthy VM Internet ping, valid PDU sessions,
and failed UE Internet ping narrow the difference to the UE data path; a missing
NAT rule is supporting evidence, while firewall/UPF/return-route hypotheses still
need distinguishing observations. On a no-NAT DNN, failed Internet ICMP can be the
intended outcome: inspect `isolated` gateway and completed Internet-probe details.
[Open5GS troubleshooting](https://open5gs.org/open5gs/docs/troubleshoot/01-simple-issues/)
also separates service/configuration, subscriber/DNN and host-network concerns.
