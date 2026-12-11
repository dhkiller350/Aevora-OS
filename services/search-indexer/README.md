# Aevora Search Indexer

This service builds and queries the local Aevora Search index using SQLite FTS5.

## Run

```bash
python3 services/search-indexer/search_indexer.py
```

Optional environment variables:

- `AEVORA_SEARCH_PORT` — HTTP port, default `5050`
- `AEVORA_SEARCH_DB` — SQLite database path, default `database/search.db`
- `AEVORA_SCAN_DIRS` — colon-separated project folders to scan
- `AEVORA_APPLICATION_DIRS` — colon-separated Linux `.desktop` folders; defaults to `/usr/share/applications` and `~/.local/share/applications`

## Endpoints

- `GET /health`
- `GET /search?q=desktop&type=file&limit=40`
- `POST /reindex`

Only the installed application registry and text files that exist under the Aevora project are indexed. The service does not insert placeholder records.