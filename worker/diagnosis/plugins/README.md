# Diagnosis plugins

The shared registry discovers local installed implementations from enabled metadata
owned by `diagnosis`. Checks/logs use the observation policy established in #93;
iPerf additionally requires `allow_active_probes=True`. Mutations remain unavailable.

| Tool | Effect | Input |
| --- | --- | --- |
| `checks__get_checks` | observation | Empty object; deployment-owned VM checks including existing peer ICMP. |
| `logs__read_logs` | observation | Deployed component source, optional filter/limit and since deploy or minutes. |
| `iperf__run` | active_probe | Same-DNN source/destination IMSIs, TCP/UDP, duration, bitrate per stream, streams and forward/reverse direction. |

There is no dedicated ping plugin or duplicate peer tool. Existing snd-check reports
carry sample coverage, packet loss and RTT. iPerf reports sent/received bitrate,
TCP retransmissions and UDP jitter/loss with units. Successful execution is evidence
collection, not QoS acceptance. Safety limits bound load and time independently of
network performance; `SND_IPERF_LIMITS` selects an operator-owned limits file.

```python
from worker.diagnosis.session import DiagnosisSession

# request has already been authorized by the operator/backend.
session = DiagnosisSession(request, allow_active_probes=True)
await session.start()  # discover tools and collect existing checks
print(session.tools)
output = await session.execute('iperf__run', {
    'dnn': dnn, 'source_imsi': source_imsi, 'destination_imsi': destination_imsi,
    'protocol': 'tcp', 'duration': 3, 'bitrate': 1000000,
    'streams': 1, 'direction': 'forward',
})
print(session.health, session.evidence)
```

Custom repositories replace the default metadata catalog. Explicitly set
`agent='diagnosis'`, `version='1.0.0'` and `enabled=True` for installed plugins.
Unknown owned plugins/configs fail discovery; other agents' records are ignored.
Loading/reloading runs no remote tools. Disabling a tool takes effect on reload;
there is no hidden execution fallback. Model arguments cannot supply hosts, commands,
credentials, plugin config or implementation code.

`PluginTool.preflight` is optional, local and side-effect-free. Active adapters put
schema-independent authorization and budget checks here before any remote action.
The shared registry calls `on_started(validated_arguments)` after validation/preflight
and before invoking the handler. This generic boundary lets the session distinguish
rejected calls from admitted probes without interpreting exception strings or guessing
from tool names. Existing handlers still validate targets as defense in depth.

Pending probes use canonical validated invocation arguments. Rejections never add or
clear pending attempts. Interrupted handlers, non-JSON results and inconclusive
observations remain pending; matching completed evidence can resolve the scope.
Different targets/protocols/directions cannot resolve each other. A cancelled registry
is retired because a worker thread may continue; create a fresh session.

All tools share one copied deployment context, serialized execution and collector
budget. Evidence is bounded, attributed, scrubbed and returned as independent
snapshots. Collectors collect; the Diagnosis Agent interprets, with Python controlling
health and validating outcome/references. No repair tools, RAG, orchestration or new
persistence are introduced here. See [Diagnosis](../../../docs/diagnosis.md) for CLI,
health/outcome and timeout behavior and [plugin policies](review.md) for owner filtering.
