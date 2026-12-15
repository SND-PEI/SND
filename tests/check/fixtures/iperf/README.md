These are upstream-derived regression inputs, **not laboratory captures**.
Source: https://github.com/esnet/iperf/blob/3.16/src/iperf_error.c
`iperf_strerror`, `IECONNECT` sets the connection prefix; the `perr` path appends
`: ` and `strerror(errno)`. Inputs combine that prefix with Linux LC_ALL=C errno
text. Unrelated errors are negative controls. Legacy inputs remain in the test.
Actual Ubuntu 24.04 S2/S3 clone captures remain pending; record version, command,
exit code and raw JSON without replacing this provenance.
