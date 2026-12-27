import gc
import sqlite3

import pytest

import app as fh_app


def test_production_without_secret_key_fails_closed(tmp_path, monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.setenv("FLASK_DEBUG", "false")
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        fh_app.create_app(
            {
                "DATABASE": str(tmp_path / "prod.db"),
                "UPLOAD_FOLDER": str(tmp_path / "uploads"),
                "AUTO_INIT": False,
                "TESTING": False,
            }
        )


def test_init_db_creates_no_admin_or_demo_users(app, db_ctx):
    with db_ctx() as db:
        assert db.execute("SELECT COUNT(*) FROM categories").fetchone()[0] == 8
        assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM services").fetchone()[0] == 0


def test_seed_demo_is_idempotent_non_privileged_and_preserves_images(app, db_ctx):
    first = fh_app.seed_demo_data(app.config["DATABASE"], target_services=16)
    assert first["users_inserted"] == 14
    assert first["services_inserted"] == 16

    with db_ctx() as db:
        # No admin account may be created by demo seeding.
        assert db.execute("SELECT COUNT(*) FROM users WHERE is_admin=1").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM services WHERE is_demo=1").fetchone()[0] == 16
        svc = db.execute("SELECT id FROM services ORDER BY id LIMIT 1").fetchone()
        db.execute("UPDATE services SET image_url='/uploads/custom_keep.png' WHERE id=?", (svc["id"],))
        db.execute("UPDATE users SET name='Custom Edited Seller' WHERE email='alice@demo.com'")

    # Re-running seed_demo_data and init_db must NOT duplicate rows or overwrite custom data.
    second = fh_app.seed_demo_data(app.config["DATABASE"], target_services=16)
    fh_app.init_db(app.config["DATABASE"])
    assert second["users_inserted"] == 0
    assert second["services_inserted"] == 0

    with db_ctx() as db:
        assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 14
        assert db.execute("SELECT COUNT(*) FROM services").fetchone()[0] == 16
        kept_img = db.execute("SELECT image_url FROM services WHERE id=?", (svc["id"],)).fetchone()["image_url"]
        kept_name = db.execute("SELECT name FROM users WHERE email='alice@demo.com'").fetchone()["name"]
        assert kept_img == "/uploads/custom_keep.png"
        assert kept_name == "Custom Edited Seller"


def test_cli_create_admin_and_rotate_password(app, db_ctx, monkeypatch):
    runner = app.test_cli_runner()
    monkeypatch.setenv("ADMIN_PASSWORD", "FirstStrongPass1!")
    res = runner.invoke(args=["create-admin", "--email", "owner@example.invalid", "--name", "Owner"])
    assert res.exit_code == 0, res.output
    assert "FirstStrongPass1!" not in res.output

    # Refuses creating duplicate email
    dup = runner.invoke(args=["create-admin", "--email", "owner@example.invalid"])
    assert dup.exit_code != 0

    # Login works with first password
    client = app.test_client()
    r1 = client.post("/login", data={"email": "owner@example.invalid", "password": "FirstStrongPass1!"})
    assert r1.status_code == 302
    assert client.get("/admin").status_code == 200
    client.get("/logout")

    # Rotate password explicitly (solves INSERT OR IGNORE leaving stale hash)
    monkeypatch.setenv("ADMIN_PASSWORD", "SecondStrongPass2!")
    rot = runner.invoke(args=["set-admin-password", "--email", "owner@example.invalid"])
    assert rot.exit_code == 0, rot.output
    assert "SecondStrongPass2!" not in rot.output

    old_login = client.post("/login", data={"email": "owner@example.invalid", "password": "FirstStrongPass1!"})
    assert old_login.status_code == 200
    assert b"Invalid email or password" in old_login.data

    new_login = client.post("/login", data={"email": "owner@example.invalid", "password": "SecondStrongPass2!"})
    assert new_login.status_code == 302
    assert client.get("/admin").status_code == 200

    # Weak passwords are rejected
    monkeypatch.setenv("ADMIN_PASSWORD", "short")
    weak = runner.invoke(args=["create-admin", "--email", "weak@example.invalid"])
    assert weak.exit_code != 0


def test_storage_validation_refuses_corrupt_db_and_invalid_paths(tmp_path):
    bad_db = tmp_path / "corrupt.db"
    bad_db.write_bytes(b"not a sqlite database file at all")
    upload_dir = tmp_path / "uploads"

    with pytest.raises(RuntimeError, match="unreadable or corrupted"):
        fh_app.validate_storage_paths(str(bad_db), str(upload_dir))
    # Existing corrupt file must remain untouched (never deleted/overwritten)
    assert bad_db.read_bytes() == b"not a sqlite database file at all"

    file_as_dir = tmp_path / "not_a_dir"
    file_as_dir.write_text("hi", encoding="utf-8")
    with pytest.raises(RuntimeError, match="Upload path points to a file"):
        fh_app.validate_storage_paths(str(tmp_path / "ok.db"), str(file_as_dir))

    with pytest.raises(RuntimeError, match="points to a directory"):
        fh_app.validate_storage_paths(str(tmp_path), str(upload_dir))


def test_connections_closed_across_requests(client):
    gc.collect()
    before = sum(1 for o in gc.get_objects() if isinstance(o, sqlite3.Connection))
    for _ in range(10):
        assert client.get("/").status_code == 200
    gc.collect()
    after = sum(1 for o in gc.get_objects() if isinstance(o, sqlite3.Connection))
    assert after <= before + 1
