"""Project Noor — local entry point.

Run locally:
    pip install -r requirements.txt
    cp .env.example .env       # then edit .env (or leave key empty for DEMO mode)
    python run.py

Then open http://127.0.0.1:5000

On Render this file is NOT used — Render runs:
    gunicorn "app:create_app()" --workers 2 --threads 4 --timeout 60
(see render.yaml)
"""
import os
from app import create_app

app = create_app()


if __name__ == "__main__":
    # SECURITY: the Werkzeug debugger lets anyone who can reach it run
    # Python code on your machine. So:
    #   - debug is OFF unless FLASK_DEBUG=1
    #   - we listen on 127.0.0.1 (this computer only), not 0.0.0.0
    #     (set HOST=0.0.0.0 only if you really need to test from a phone,
    #      and never together with FLASK_DEBUG=1 on a shared network).
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    host = os.environ.get("HOST", "127.0.0.1")
    app.run(host=host, port=int(os.environ.get("PORT", "5000")), debug=debug)
