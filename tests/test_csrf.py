import io
import os
import re

from flask.testing import FlaskClient

from conftest import create_service


def _extract_meta_csrf(html):
    m = re.search(r'<meta name="csrf-token" content="([^"]+)"', html)
    assert m, "Missing <meta name='csrf-token'> in rendered HTML"
    return m.group(1)


def _extract_form_csrf(html):
    m = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert m, "Missing hidden csrf_token input in rendered form"
    return m.group(1)


def _tiny_png():
    return io.BytesIO(
        b"\x89PNG\r\n\x1a\n"
        b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
        b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0"
        b"\x00\x00\x00\x00IEND\xaeB`\x82"
    )


def test_csrf_missing_and_invalid_rejected_on_auth_and_support(raw_client, db_ctx):
    # Missing CSRF token -> 400 on /login, /signup, /support
    for path, data in [
        ("/login", {"email": "x@example.invalid", "password": "password123"}),
        ("/signup", {"name": "Blocked", "email": "b@example.invalid", "password": "password123", "role": "buyer"}),
        ("/support", {"name": "A", "email": "a@example.invalid", "subject": "S", "message": "M"}),
    ]:
        r_missing = raw_client.post(path, data=data)
        assert r_missing.status_code == 400, path
        r_bad = raw_client.post(path, data={**data, "csrf_token": "invalid-token"})
        assert r_bad.status_code == 400, path

    with db_ctx() as db:
        assert db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM support_tickets").fetchone()[0] == 0

    # Valid hidden form token succeeds on /signup
    token = _extract_form_csrf(raw_client.get("/signup").get_data(as_text=True))
    r_ok = raw_client.post(
        "/signup",
        data={
            "csrf_token": token,
            "name": "Allowed Buyer",
            "email": "allowed@example.invalid",
            "password": "password123",
            "role": "buyer",
        },
        follow_redirects=False,
    )
    assert r_ok.status_code == 302


def test_csrf_protects_json_api_and_ajax_endpoints(raw_client, db_ctx, actors):
    # /api/chat missing & invalid -> 400 JSON
    r_miss = raw_client.post("/api/chat", json={"message": "logo"})
    assert r_miss.status_code == 400
    assert "error" in r_miss.get_json()

    r_bad = raw_client.post("/api/chat", json={"message": "logo"}, headers={"X-CSRFToken": "bad"})
    assert r_bad.status_code == 400
    assert "error" in r_bad.get_json()

    # Valid header token succeeds on /api/chat
    meta_tok = _extract_meta_csrf(raw_client.get("/").get_data(as_text=True))
    r_ok = raw_client.post("/api/chat", json={"message": "hello"}, headers={"X-CSRFToken": meta_tok})
    assert r_ok.status_code == 200
    assert "reply" in r_ok.get_json()

    # Log in seller with valid CSRF token
    login_tok = _extract_form_csrf(raw_client.get("/login").get_data(as_text=True))
    assert raw_client.post(
        "/login",
        data={"csrf_token": login_tok, "email": actors["seller"]["email"], "password": actors["seller"]["password"]},
    ).status_code == 302

    # AJAX /toggle_availability missing/invalid -> 400 JSON; valid -> 200
    assert raw_client.post("/toggle_availability", headers={"X-Requested-With": "XMLHttpRequest"}).status_code == 400
    assert raw_client.post("/toggle_availability", headers={"X-Requested-With": "XMLHttpRequest", "X-CSRFToken": "wrong"}).status_code == 400
    sess_tok = _extract_meta_csrf(raw_client.get("/").get_data(as_text=True))
    r_tog = raw_client.post("/toggle_availability", headers={"X-Requested-With": "XMLHttpRequest", "X-CSRFToken": sess_tok})
    assert r_tog.status_code == 200
    assert "is_available" in r_tog.get_json()


def test_csrf_protects_multipart_upload_save_checkout_and_admin(app, raw_client, db_ctx, actors):
    upload_dir = app.config["UPLOAD_FOLDER"]
    before_files = set(os.listdir(upload_dir))

    # Log in seller
    tok = _extract_form_csrf(raw_client.get("/login").get_data(as_text=True))
    raw_client.post(
        "/login",
        data={"csrf_token": tok, "email": actors["seller"]["email"], "password": actors["seller"]["password"]},
    )

    # Multipart upload without CSRF -> 400 and NO file written
    r_miss = raw_client.post(
        "/post-service",
        data={
            "title": "Blocked Upload Service",
            "description": "Long description that should be rejected by CSRF.",
            "price": "2000",
            "delivery_days": "3",
            "category_id": str(actors["categories"]["design"]),
            "image_file": (_tiny_png(), "blocked.png"),
        },
        content_type="multipart/form-data",
    )
    assert r_miss.status_code == 400
    assert set(os.listdir(upload_dir)) == before_files

    # Multipart upload with valid form CSRF -> 302 and file saved
    post_tok = _extract_form_csrf(raw_client.get("/post-service").get_data(as_text=True))
    r_ok = raw_client.post(
        "/post-service",
        data={
            "csrf_token": post_tok,
            "title": "CSRF Verified Service",
            "description": "Long description accepted with valid CSRF token.",
            "price": "2500",
            "delivery_days": "3",
            "category_id": str(actors["categories"]["design"]),
            "image_file": (_tiny_png(), "allowed.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    assert r_ok.status_code == 302
    svc_id = int(r_ok.headers["Location"].rstrip("/").split("/")[-1])
    assert len(os.listdir(upload_dir)) == len(before_files) + 1

    # Save & checkout rejected without CSRF for buyer
    raw_client.get("/logout")
    b_tok = _extract_form_csrf(raw_client.get("/login").get_data(as_text=True))
    raw_client.post(
        "/login",
        data={"csrf_token": b_tok, "email": actors["buyer"]["email"], "password": actors["buyer"]["password"]},
    )
    assert raw_client.post(f"/services/{svc_id}/save").status_code == 400
    assert raw_client.post(f"/services/{svc_id}/place-order", data={"payment_method": "upi"}).status_code == 400
    assert raw_client.post("/account/delete").status_code == 400

    chk_tok = _extract_form_csrf(raw_client.get(f"/services/{svc_id}/checkout").get_data(as_text=True))
    r_ord = raw_client.post(
        f"/services/{svc_id}/place-order",
        data={"csrf_token": chk_tok, "payment_method": "upi"},
        follow_redirects=False,
    )
    assert r_ord.status_code == 302

    # Admin action rejected without CSRF
    raw_client.get("/logout")
    a_tok = _extract_form_csrf(raw_client.get("/login").get_data(as_text=True))
    raw_client.post(
        "/login",
        data={"csrf_token": a_tok, "email": actors["admin"]["email"], "password": actors["admin"]["password"]},
    )
    assert raw_client.post(f"/admin/users/{actors['buyer']['id']}/ban", data={"action": "ban"}).status_code == 400
    with db_ctx() as db:
        assert db.execute("SELECT is_banned FROM users WHERE id=?", (actors["buyer"]["id"],)).fetchone()["is_banned"] == 0


def test_cross_session_csrf_token_is_rejected(app):
    c1 = FlaskClient(app, app.response_class)
    c2 = FlaskClient(app, app.response_class)
    tok1 = _extract_meta_csrf(c1.get("/").get_data(as_text=True))
    c2.get("/")
    r = c2.post("/api/chat", json={"message": "logo"}, headers={"X-CSRFToken": tok1})
    assert r.status_code == 400
