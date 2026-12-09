"""Run the complete local tracker in the browser on a chosen loopback port."""

import argparse
import uvicorn
from api.db import LOCAL
from api.tracker import app

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args()
    if not LOCAL:
        parser.error(
            "For hosted service use api.tracker:app with your production configuration."
        )
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)
