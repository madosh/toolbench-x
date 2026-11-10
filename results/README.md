# results/

Every `make bench` writes `results/<run_id>/` here. The directory is gitignored except for
`reference/` and `sensitivity/`, which hold the committed runs listed in the main README.
`reference/` holds:

- two **headline** runs (local and netem) from a GCP e2-standard-4 VM at a clean commit;
- one Windows development-laptop run, kept to show the pipeline and its Windows caveats — not
  a source of quotable numbers.

Regenerate any report with `make report RUN=results/reference/<run_id>`.

All committed runs were measured with 3 rounds per cell. Their parquet files are untouched; their
reports were regenerated on 2026-11-10 after the interval method changed from a bootstrap over
single calls to a t-interval over per-round deltas (METHODOLOGY M5, SPEC D23). Expect wide
intervals: three rounds are weak evidence for any delta under about half a millisecond. None of
them uses the `netem-remote` placement yet.

Committed per run: the parquet files, `meta.json`, `conformance.json`, `REPORT.md` and the SVG
charts. Not committed: process logs, the A5/A6 audit logs and the per-size token labs. Those are
operational output, not measurements (SPEC D20).

`sensitivity/` holds the two A1p runs (arms A0, A1, A1p, A4) that test whether UTCP's network
cost comes from the protocol or from the utcp-http plugin's per-call connection. They ran on a
separate VM at commit `e52d716` and also serve as a replication of the headline numbers.

It also holds three runs at commit `70b7b16` from a third VM: A4j local and netem (MCP with
`json_response=True`), and a Toxiproxy netem run (arms A0, A1, A1p, A4) that shows Toxiproxy hides
the per-connection cost that the lab's own proxy charges.
