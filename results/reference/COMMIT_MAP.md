# Commit map for the reference runs

Each run's `meta.json` records the commit it ran from. Before the repository was first pushed,
its history was rewritten to edit commit *messages* only, so every commit hash changed while
every file tree stayed byte-identical. The raw run data is left untouched; this table maps the
hashes it records to the published history. The tree hash proves the code is the same.

| Recorded in `meta.json` | Published commit | Tree (identical) | Runs |
|---|---|---|---|
| `9ca078b` | `c6e269f` | `5f3364197e3b` | `20261108T231003Z-local-b56aa9`, `20261108T232129Z-netem-b56aa9` (headline) |
| `f918aff` | `49976b5` | `0168703a190f` | `20261107T160451Z-local-5bb9e5` (Windows dev laptop) |

Check it yourself: `git rev-parse c6e269f^{tree}` prints a tree hash starting `5f3364197e3b`.
