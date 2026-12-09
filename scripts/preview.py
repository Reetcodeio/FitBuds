"""Serve the bundled Expo web client and local API on the same loopback port."""

import uvicorn
from api.db import LOCAL
from api.tracker import app

if __name__ == "__main__":
    if not LOCAL:
        raise SystemExit("The bundled preview is for local development.")
    print("Open http://127.0.0.1:8000 in your browser.", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=8000, access_log=False)
