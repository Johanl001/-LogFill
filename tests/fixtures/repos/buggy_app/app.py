"""A buggy application with missing logs."""

import requests
from fastapi import FastAPI, HTTPException

app = FastAPI()


def calculate() -> int:
    """Calculate with swallowed exception."""
    try:
        val = 10 // 0
        return val
    except ZeroDivisionError:
        pass
    return 0


def fetch_remote() -> dict[str, str]:
    """Fetch remote resource with unlogged I/O failure."""
    try:
        resp = requests.get('https://example.com/api')
        return dict(resp.json())
    except Exception:
        return {}


@app.get('/items/{item_id}')
def get_item(item_id: int) -> dict[str, int]:
    """Route without outcome log."""
    if item_id < 0:
        raise HTTPException(status_code=400, detail='Invalid item ID')
    return {'id': item_id}
