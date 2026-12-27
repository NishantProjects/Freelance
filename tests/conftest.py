import os
import sys
from pathlib import Path

os.environ["FREELANCEHUB_SKIP_DEFAULT_APP"] = "1"
os.environ["FREELANCEHUB_AUTO_INIT"] = "0"

REPO_ROOT = Path(__file__).resolve().parent.parent
PKG_DIR = REPO_ROOT / "freelancehub"
if str(PKG_DIR) not in sys.path:
    sys.path.insert(0, str(PKG_DIR))

from flask.testing import FlaskClient  # noqa: E402
import pytest  # noqa: E402
import app as fh_app  # noqa: E402


class _CsrfTestClient(FlaskClient):
    """Test client that sends real Flask-WTF CSRF tokens (CSRF stays ENABLED)."""

    def _current_csrf_token(self):
        from flask import session as flask_session
        from flask_wtf.csrf import generate_csrf

        with self.session_transaction() as sess:
            with self.application.test_request_context():
                if "csrf_token" in sess:
                    flask_session["csrf_token"] = sess["csrf_token"]
                token = generate_csrf()
                sess["csrf_token"] = flask_session["csrf_token"]
                return token

    def open(self, *args, **kwargs):
        method = (kwargs.get("method") or (args[1] if len(args) > 1 else "GET")).upper()
        if method in ("POST", "PUT", "PATCH", "DELETE") and kwargs.pop("include_csrf", True):
            headers = dict(kwargs.get("headers") or {})
            if not any(k.lower() in ("x-csrftoken", "x-csrf-token") for k in headers):
                token = self._current_csrf_token()
                if token:
                    headers["X-CSRFToken"] = token
            kwargs["headers"] = headers
        return super().open(*args, **kwargs)


@pytest.fixture()
def app(tmp_path):
    db_path = tmp_path / "test_freelancehub.db"
    upload_dir = tmp_path / "uploads"
    flask_app = fh_app.create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-only-secret-key-not-for-prod",
            "DATABASE": str(db_path),
            "UPLOAD_FOLDER": str(upload_dir),
            "AUTO_INIT": True,
            "SEED_DEMO": False,
        }
    )
    return flask_app


@pytest.fixture()
def client(app):
    app.test_client_class = _CsrfTestClient
    return app.test_client()


@pytest.fixture()
def raw_client(app):
    """Unwrapped Flask test client for verifying missing/invalid CSRF rejection."""
    return FlaskClient(app, app.response_class)


@pytest.fixture()
def db_ctx(app):
    def _connect():
        return fh_app.get_db(app.config["DATABASE"])
    return _connect


@pytest.fixture()
def actors(app, db_ctx):
    """Create isolated buyer, second buyer, seller, and admin accounts."""
    from werkzeug.security import generate_password_hash

    with db_ctx() as db:
        users = [
            ("Test Buyer", "buyer@example.invalid", "buyerpass123", "buyer", 0),
            ("Second Buyer", "buyer2@example.invalid", "buyerpass123", "buyer", 0),
            ("Test Seller", "seller@example.invalid", "sellerpass123", "seller", 0),
            ("Test Admin", "admin@example.invalid", "adminpass1234", "seller", 1),
        ]
        ids = {}
        for name, email, pw, role, is_admin in users:
            db.execute(
                "INSERT INTO users (name, email, password_hash, role, is_admin, is_demo) VALUES (?, ?, ?, ?, ?, 0)",
                (name, email, generate_password_hash(pw), role, is_admin),
            )
            ids[email] = db.execute("SELECT last_insert_rowid()").fetchone()[0]
        cat_rows = db.execute("SELECT id, slug FROM categories").fetchall()
        cats = {r["slug"]: r["id"] for r in cat_rows}
    return {
        "buyer": {"id": ids["buyer@example.invalid"], "email": "buyer@example.invalid", "password": "buyerpass123"},
        "buyer2": {"id": ids["buyer2@example.invalid"], "email": "buyer2@example.invalid", "password": "buyerpass123"},
        "seller": {"id": ids["seller@example.invalid"], "email": "seller@example.invalid", "password": "sellerpass123"},
        "admin": {"id": ids["admin@example.invalid"], "email": "admin@example.invalid", "password": "adminpass1234"},
        "categories": cats,
    }


def login(client, email, password):
    client.get("/logout")
    return client.post("/login", data={"email": email, "password": password}, follow_redirects=False)


def create_service(db_ctx, seller_id, category_id, title="Sample Logo Design Service", price=3000, delivery_days=3, is_approved=1, is_demo=0, view_count=0, packages=None, image_url=None):
    import json

    with db_ctx() as db:
        db.execute(
            """INSERT INTO services
               (title, description, price, delivery_days, category_id, seller_id, tags, image_url, view_count, is_approved, is_demo, packages)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                title,
                "Detailed description covering deliverables, scope, and revisions for this service.",
                price,
                delivery_days,
                category_id,
                seller_id,
                json.dumps(["logo", "design"]),
                image_url,
                view_count,
                is_approved,
                is_demo,
                json.dumps(packages) if packages else None,
            ),
        )
        return db.execute("SELECT last_insert_rowid()").fetchone()[0]
