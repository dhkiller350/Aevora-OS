# Aevora Files service

This service is the only write boundary used by the Aevora Files prototype. It exposes configured development roots and rejects traversal, symlink escapes, root deletion, and writes outside those roots.

```bash
python3 services/file-manager/file_manager.py
```

Set `AEVORA_FILE_ROOTS` to a colon-separated list of allowed folders when running in a different environment.