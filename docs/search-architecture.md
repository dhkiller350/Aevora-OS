# Aevora Search architecture

`apps/search` is the first search client. `services/search-indexer` owns the local SQLite FTS5 index.

## Sources

The indexer reads:

1. Valid application entries from `apps/registry.json`.
2. Text files that exist under the project source directories.
3. Script and service files as command-searchable records.
4. Configuration-shaped files as setting-searchable records.

The index is rebuilt from current disk state at service startup or with `POST /reindex`. No demo records are inserted.

## Boundaries

- SQLite FTS5 is the only search index required for the local prototype.
- The search client talks to the local service over HTTP.
- The app registry remains the source of truth for launcher applications.
- Future file providers can add indexed records without changing the client response shape.