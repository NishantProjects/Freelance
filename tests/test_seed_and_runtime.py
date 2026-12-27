import os
from pathlib import Path
import sqlite3
import subprocess
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_env_seed_demo_fresh_db_and_repeated_startup(tmp_path, monkeypatch):
    import app as fh_app

    db_path = tmp_path / "seed_env.db"
    up_dir = tmp_path / "seed_uploads"
    monkeypatch.setenv("FREELANCEHUB_SEED_DEMO", "1")
    monkeypatch.setenv("FREELANCEHUB_AUTO_INIT", "1")

    a1 = fh_app.create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "seed-env-test-secret",
            "DATABASE": str(db_path),
            "UPLOAD_FOLDER": str(up_dir),
            "AUTO_INIT": True,
            "SEED_DEMO": True,
        }
    )
    with fh_app.get_db(a1.config["DATABASE"]) as db:
        assert db.execute("SELECT COUNT(*) FROM categories").fetchone()[0] == 8
        assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 14
        assert db.execute("SELECT COUNT(*) FROM users WHERE is_admin=1").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM services WHERE is_demo=1").fetchone()[0] == 48
        first_svc_id = db.execute("SELECT id FROM services ORDER BY id LIMIT 1").fetchone()["id"]
        db.execute("UPDATE services SET image_url='/uploads/kept.png' WHERE id=?", (first_svc_id,))

    # Second startup on the same DB must stay idempotent and preserve modifications
    fh_app.create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "seed-env-test-secret",
            "DATABASE": str(db_path),
            "UPLOAD_FOLDER": str(up_dir),
            "AUTO_INIT": True,
            "SEED_DEMO": True,
        }
    )
    with fh_app.get_db(str(db_path)) as db:
        assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 14
        assert db.execute("SELECT COUNT(*) FROM users WHERE is_admin=1").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM services").fetchone()[0] == 48
        assert db.execute("SELECT image_url FROM services WHERE id=?", (first_svc_id,)).fetchone()["image_url"] == "/uploads/kept.png"


def test_concurrent_multi_worker_startup_with_seed_demo(tmp_path):
    db_path = tmp_path / "multiworker.db"
    up_dir = tmp_path / "multiworker_uploads"
    env = os.environ.copy()
    env.update(
        {
            "SECRET_KEY": "multiworker-test-secret-not-for-prod",
            "FLASK_DEBUG": "false",
            "FREELANCEHUB_DB_PATH": str(db_path),
            "FREELANCEHUB_UPLOAD_DIR": str(up_dir),
            "FREELANCEHUB_AUTO_INIT": "1",
            "FREELANCEHUB_SEED_DEMO": "1",
            "FREELANCEHUB_SKIP_DEFAULT_APP": "0",
        }
    )
    code = f"import sys; sys.path.insert(0, r'{REPO_ROOT / 'freelancehub'}'); import app; assert app.app is not None"
    procs = [subprocess.Popen([sys.executable, "-c", code], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(4)]
    results = [(p.wait(timeout=30), p.stdout.read(), p.stderr.read()) for p in procs]
    for rc, out, err in results:
        assert rc == 0, f"Worker failed rc={rc}: {err}\n{out}"

    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0] == 8
        assert conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 14
        assert conn.execute("SELECT COUNT(*) FROM users WHERE is_admin=1").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM services WHERE is_demo=1").fetchone()[0] == 48
    finally:
        conn.close()


def test_render_and_ci_python_version_config():
    py_ver = (REPO_ROOT / ".python-version").read_text(encoding="utf-8").strip()
    assert py_ver == "3.11"
    render_yaml = (REPO_ROOT / "render.yaml").read_text(encoding="utf-8")
    assert "runtime: python" in render_yaml
    assert "pythonVersion:" not in render_yaml
    assert "FREELANCEHUB_SEED_DEMO" in render_yaml
    assert "SESSION_COOKIE_SECURE" in render_yaml
    ci_yaml = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert 'python-version-file: ".python-version"' in ci_yaml
    root_req = (REPO_ROOT / "requirements.txt").read_text(encoding="utf-8")
    pkg_req = (REPO_ROOT / "freelancehub" / "requirements.txt").read_text(encoding="utf-8")
    assert root_req == pkg_req
    assert "flask-wtf" in root_req.lower()
