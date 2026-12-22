"""Application entry point for SmartSpend."""

import os
from app import create_app

app = create_app()

if __name__ == "__main__":
    is_prod = os.getenv("FLASK_ENV", "development").strip().lower() == "production"
    debug_mode = False if is_prod else (os.getenv("FLASK_DEBUG", "1") == "1")
    port = int(os.getenv("PORT", "5000"))
    host = "0.0.0.0" if is_prod else "127.0.0.1"
    app.run(host=host, port=port, debug=debug_mode)
