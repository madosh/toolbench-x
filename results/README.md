# results/

Every `make bench` writes `results/<run_id>/` here. The directory is gitignored except for
`reference/` and `sensitivity/`, which hold the committed runs listed in the main README.
`reference/` holds:

- three **headline** runs (local, netem, netem-remote; 8 arms, 10 rounds, one clean commit
  `93a8d36`, one GCP e2-standard-4 VM);
- the earlier headline pair (local and netem, 3 rounds, 6 arms, commit `c6e269f`), superseded by
  the new runs but kept: it carries the RQ3 mini-run in its `llm/` folder;
- one Windows development-laptop run, kept to show the pipeline and its Windows caveats, not
  a source of quotable numbers.

Regenerate any report with `make report RUN=results/reference/<run_id>`.

The earlier pair and everything under `sensitivity/` were measured with 3 rounds. Their parquet
files are untouched; their reports were regenerated on 2026-11-10 after the interval method changed
from a bootstrap over single calls to a t-interval over per-round deltas (METHODOLOGY M5, SPEC
D23), so expect wide intervals: three rounds are weak evidence for any delta under about half a
millisecond. The three headline runs use 10 rounds and the `netem-remote` placement is committed
only there.

`sensitivity/` holds the two A1p runs (arms A0, A1, A1p, A4) that test whether UTCP's network
cost comes from the protocol or from the utcp-http plugin's per-call connection. They ran on a
separate VM at commit `e52d716` and also serve as a replication of the headline numbers.

It also holds three runs at commit `70b7b16` from a third VM: A4j local and netem (MCP with
`json_response=True`), and a Toxiproxy netem run (arms A0, A1, A1p, A4) that shows Toxiproxy hides
the per-connection cost that the lab's own proxy charges.

From 2026-11-17, one VM (machine id `1a778dc17718`), 10 rounds each:

- A4h (MCP server on the high-level `MCPServer`): local, netem, netem-remote at commit `e351758`
  (arms A0, A4, A4h). The first attempt crashed on a keep-alive race and was discarded; the fix
  (`harness/serving.py`, 30 s server keep-alive) is in `e351758`.
- A4l (MCP on the 2025-11-25 handshake era): local, netem, netem-remote at commit `6fd8fe9`
  (arms A0, A4, A4l).
- HTTPS (`--tls`, TLS 1.3) at commit `0f12e2d` (arms A0, A1, A1p, A3, A4, A5, A6): local and
  netem-remote; and netem-remote with a 20 ms ± 5 ms tool behind the API (`--tool-latency-ms 20`,
  arms A0, A1, A1p, A4, A5, A6).
- Capture overhead check at commit `aad6055` (dashboard branch; arms A0, A1, A1p, A3, A4, A4j, A5, A6,
  `local`): one run with capture, one with `--no-capture`. The first carries a `live.jsonl`; its
  capture files are not committed.

