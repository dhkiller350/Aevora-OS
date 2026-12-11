# Aevora Configuration

`configuration.py` is the single configuration authority for the prototype. It stores validated values in SQLite and exposes a small local HTTP API:

- `GET /schema`
- `GET /settings`
- `PUT /settings` with `{ "key", "category", "value" }`
- `GET /health`

Run it with:

```bash
python3 services/config/configuration.py
```