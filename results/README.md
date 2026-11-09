# results/

Every `make bench` writes `results/<run_id>/` here. The directory is gitignored except for
`reference/`, which holds the committed runs listed in the main README:

- two **headline** runs (local and netem) from a GCP e2-standard-4 VM at a clean commit;
- one Windows development-laptop run, kept to show the pipeline and its Windows caveats — not
  a source of quotable numbers.

Regenerate any report with `make report RUN=results/reference/<run_id>`.

Committed per run: the parquet files, `meta.json`, `conformance.json`, `REPORT.md` and the SVG
charts. Not committed: process logs, the A5/A6 audit logs and the per-size token labs. Those are
operational output, not measurements (SPEC D20).
