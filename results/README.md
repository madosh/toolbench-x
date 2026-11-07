# results/

Every `make bench` writes `results/<run_id>/` here. The directory is gitignored except for
`reference/`, which holds one committed run so readers can see the full pipeline output and
regenerate its report with `make report RUN=results/reference/<run_id>`.

Committed per run: the parquet files, `meta.json`, `conformance.json`, `REPORT.md` and the SVG
charts. Not committed: process logs, the A5/A6 audit logs and the per-size token labs. Those are
operational output, not measurements (SPEC D20).

The current reference run comes from a Windows development laptop and is **not** a source of
headline numbers. See the README.
