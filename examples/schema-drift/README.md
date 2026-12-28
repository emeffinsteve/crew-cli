# Schema drift checker (example)

Crew does not publish an API changelog. This script reads the published
GraphQL docs at https://docs.trycrew.com/, records the docs version, root
queries, root mutations (including deprecation), types and fields, and
compares them with a saved baseline snapshot. It is useful for maintainers
and for anyone who forks `crew-cli` and wants to know when the API changed.

It can also read the CLI's GraphQL documents and report:

- CLI root queries or mutations that the baseline had and the live docs removed,
- CLI roots that are not in the published docs (these may be reverse-engineered from the web app),
- CLI field selections that the published parent type does not have, marked
  when the field was removed since the baseline.

## Requirements

- Python 3.11+, standard library only
- Network access to docs.trycrew.com, or a saved copy of the page

## Run

```bash
cd examples/schema-drift

# Save today's docs as a baseline
python3 check_drift.py --save-snapshot baseline.json

# Later: compare the live docs with the baseline
python3 check_drift.py --baseline baseline.json

# Also check the CLI's queries
python3 check_drift.py --baseline baseline.json --queries-file ../../src/crewcli/queries.py

# Offline, from a saved copy of the docs page (HTML or snapshot JSON)
curl -sS https://docs.trycrew.com/ > live-docs.html
python3 check_drift.py --live-file live-docs.html --baseline baseline.json --json
```

Exit codes: `0` no drift, `1` drift found (or a CLI root or field removed
since the baseline), `2` usage or fetch error.

Snapshots are JSON with `version`, `captured_at`, `queries`, `mutations`
and `types`. Older parsed-docs JSON that stores each type's fields as a list
is also accepted as a baseline.
