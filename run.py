"""Local development launcher — run this from the project root."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "freelancehub"))
from app import create_app  # noqa: E402


if __name__ == "__main__":
    debug = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    app = create_app()
    print(f"FreelanceHub running on http://{host}:{port} (debug={debug})")
    app.run(debug=debug, host=host, port=port, threaded=True)
