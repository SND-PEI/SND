# PR #95: pending S2/S3 clone acceptance

**Blocking before merge.** No real S2/S3 UE traffic, Proxmox template inspection,
or Ubuntu 24.04 clone error captures were performed in this correction. The
workspace had no root `.env`, exported Proxmox/SSH access variables, or designated
test deployments. Automated tests and upstream-derived fixtures are not laboratory
observations. Do not reuse active deployments or rebuild shared infrastructure.

## Preparation

1. An operator provides isolated S2 and S3 clone deployments, their exact deployed
   NetworkSpecs/revisions and inventories, and SSH credentials. Use the existing
   `shared/examples/scenarios/s2.json` and `s3.json` through the normal deployment
   workflow. For same-DNN pairs S3 needs at least two UEs in the selected DNN;
   record any count override and the actual generated IMSIs. Cross-DNN pairs are
   deliberately unauthorized. Do not substitute an unrelated running VM.
2. Rebuild/replace templates lacking iperf3 through `infrastructure/ansible/install.yml`
   and the normal preparation workflow, with separate infrastructure authorization.
   Verify the configured template and `iperf3 --version` on its new clones. No
   template ID change is prescribed. Disable the automatic iperf3 daemon there.
3. Install this branch's checker and `shared/iperf_limits.py` through the check
   role. Keep worker/VM operator limits synchronized. Ordinary deployments using
   an older template must still work; only iperf3 should be unavailable.
4. Save the original expected.json, deployment revision, clone IDs, tool versions,
   namespace/interface/route listings, timestamps, raw stdout/exit codes, normalized
   evidence and socket/process listings before/after each run. Keep credentials
   and subscriber secrets out of committed captures.

## Reproducible commands

On the designated UE clone, set these values from its **actual** expected.json
and discovered sessions (never use IPs or IMSIs from unit fixtures):

```bash
DNN=internet
SOURCE_IMSI=<actual-source-imsi>
DESTINATION_IMSI=<actual-destination-imsi>
sudo cat /var/lib/snd/expected.json
sudo ip netns list
sudo snd-check --timeout 5 --roles ue > baseline.json
sudo snd-check --iperf-json --dnn "$DNN" \
  --source-imsi "$SOURCE_IMSI" --destination-imsi "$DESTINATION_IMSI" \
  --protocol tcp --duration 3 --bitrate 1000000 --streams 1 \
  --direction forward > iperf-tcp-forward.json
```

Run the ordinary checker on core/gNB hosts with their respective roles too.
Repeat the iperf command for every TCP/UDP × forward/reverse combination, then
vary bitrate/duration/streams within the operator limits (for example 1 Mbit/s,
3 s, 1 stream and 2 Mbit/s, 5 s, 2 streams). No measured bitrate, jitter or loss
is an acceptance threshold. Every valid completed measurement must be `pass`.
Missing/failed evidence must never contain invented zero metrics.

For both selected namespaces inspect `ip -4 addr show`, `ip route get <peer-PDU-IP>`
and `ip -s link show dev <actual-uesimtun-interface>` before/after the test.
Use an operator-approved packet capture on those actual PDU interfaces to verify
that both directions traverse the intended data plane, rather than a management
route. Record `ss -H -ltnp` and PID/process-group ownership while the temporary
listener is running and confirm owned processes/sockets are gone afterwards.

Use a private `DiagnosisRequest` containing the actual deployed spec/revision and
inventory to invoke `create_registry(..., allow_active_probes=True)` with enabled
`PluginMetadata(plugin_id='iperf', name='iperf', description='UE traffic',
version='1.0.0', enabled=True)` in `InMemoryPluginRepository`. Load the registry,
then execute `iperf__run` using the same DNN/IMSIs/parameters as above. Save the
returned evidence JSON. The agent/CLI discovery integration is a later PR;
ordinary `--checks-only` does not invoke iperf. Validate report serialization and
observed health for `fail` versus `unavailable` as well as the raw VM output.

## Failure and lifecycle matrix

Perform fault setup only on these designated disposable clones; record and undo
it between tests. Do not change shared templates, unrelated services or active
subscriber sessions. Keep an independent cleanup path if SSH is interrupted.

| Case | Expected result and evidence |
| --- | --- |
| Active, unchanged PDU sessions with unreachable peer path | Actual iPerf3 IECONNECT error, still-owned live listener, `fail`, coverage 1/1, no metrics; save raw 3.16 JSON and exit code |
| Missing binary in either namespace/old template | `unavailable`, coverage 0/1; ordinary checks still execute |
| Missing/out-of-pool/duplicate/changed selected PDU session | `unavailable`; no substituted UE/address |
| Missing limits module | `unavailable`; ordinary core/gNB/UE and peer checks still execute |
| Invalid or explicitly missing limits config | `unavailable`; no traffic or safety-budget bypass; ordinary checks still execute |
| Foreign listener/port collision or ownership changed after launch | `unavailable`; never kill the foreign process |
| Two simultaneous runs | One lock owner; the other is `unavailable`; no overlapping load |
| Client timeout, unknown execution error, malformed JSON | `unavailable`, no invented metrics |
| TERM, SSH loss, cancelled request | Owned watchdogs bound runtime; owned groups are reaped; no unrelated process is killed |
| Completed low-throughput/high-loss measurement | `pass` with actual metrics; no performance diagnosis |

For dependency/config faults, copy the checker into a private directory on the
clone and copy the limits module beside it as `snd_iperf_limits.py`. Run that
copy with the real `--expected` file; remove only the private limits copy to
exercise missing-module behavior. Run it from outside a repository checkout so
the development `shared.iperf_limits` fallback cannot mask the missing module.
For invalid configuration use an operator-owned temporary JSON file with
`SND_IPERF_LIMITS` explicitly preserved by sudo; do not alter global limits.
Compare the ordinary checker output before/after each optional fault.

For an actual connection failure, an operator must arrange a reversible isolated
path failure that preserves both sessions and the owned listener. Capture the
client JSON during that run; do not label a mock or plain host iperf command as
S2/S3 evidence. The checked-in `tests/check/fixtures/iperf` inputs are explicitly
upstream-derived until actual clone captures are available.

Record results per scenario/protocol/direction/parameters, actual routes and
interfaces, states/coverage, process ownership and cleanup, plus any untested case.
Attach the results to PR #95. Leave merge blocked until this matrix is complete.

## Automated verification for this correction

- Full Python suite: **982 passed, 18 skipped**; skipped tests require a configured
  disposable PostgreSQL database. One existing Starlette/httpx deprecation warning.
- Checker-specific parsing/lifecycle/optional-dependency regressions and worker
  registry/authorization/report/health tests passed, including upstream 3.16 and
  legacy connection errors, unrelated errors, watchdog exits and changed ownership.
- All eight Ansible YAML files parsed; `ansible-playbook --syntax-check` passed
  for `install.yml` and `site.yml` using the existing dev inventory, without SSH
  execution. Existing apt_repository/cryptography deprecation warnings remain.
- `git diff --check` passed against the current PR #94 base. No dedicated ping
  executor, model, CLI option, plugin or registry entry was restored.

These checks validate implementation behavior with controlled prerequisites;
none completes the live acceptance matrix above.
