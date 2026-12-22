# Tomato Live

Backend scaffold for the Tomato Live order dispatch and live tracking system.

## Development

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e .
uvicorn tomato_live.main:app --reload
```

The application is intentionally scaffold-only at this stage. Routes, settings,
data models, and business logic will be added incrementally.
