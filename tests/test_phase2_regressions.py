import io
import os
import re

from conftest import create_service, login


def _tiny_png():
    return io.BytesIO(
        b"\x89PNG\r\n\x1a\n"
        b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
        b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0"
        b"\x00\x00\x00\x00IEND\xaeB`\x82"
    )


def test_completed_order_singular_and_plural_labels(client, db_ctx, actors):
    svc_id = create_service(db_ctx, actors["seller"]["id"], actors["categories"]["design"])
    html0 = client.get("/").get_data(as_text=True)
    assert "Completed Orders" in html0
    assert "Order Status Count" not in html0

    with db_ctx() as db:
        db.execute(
            "INSERT INTO orders (service_id, buyer_id, seller_id, status, payment_method, payment_ref, total_price) "
            "VALUES (?, ?, ?, 'completed', 'upi', 'DEMO901', 3000)",
            (svc_id, actors["buyer"]["id"], actors["seller"]["id"]),
        )
    html1 = client.get("/").get_data(as_text=True)
    assert "1 completed" in html1
    assert '<span class="fh-stat-label">Completed Order</span>' in html1
    assert "Order Status Count" not in html1

    with db_ctx() as db:
        db.execute(
            "INSERT INTO orders (service_id, buyer_id, seller_id, status, payment_method, payment_ref, total_price) "
            "VALUES (?, ?, ?, 'completed', 'upi', 'DEMO902', 3000)",
            (svc_id, actors["buyer"]["id"], actors["seller"]["id"]),
        )
    html2 = client.get("/").get_data(as_text=True)
    assert "2 completed" in html2
    assert '<span class="fh-stat-label">Completed Orders</span>' in html2


def test_api_chat_handles_non_dict_json_gracefully(client):
    for payload in ([1, 2, 3], "hello", 123, True):
        resp = client.post("/api/chat", json=payload)
        assert resp.status_code == 200
        assert "reply" in resp.get_json()


def test_invalid_post_edit_portfolio_do_not_leave_orphan_uploads(app, client, db_ctx, actors):
    upload_dir = app.config["UPLOAD_FOLDER"]
    login(client, actors["seller"]["email"], actors["seller"]["password"])

    before = set(os.listdir(upload_dir))
    client.post(
        "/post-service",
        data={
            "title": "x",
            "description": "too short",
            "price": "100",
            "category_id": str(actors["categories"]["design"]),
            "image_file": (_tiny_png(), "bad_post.png"),
        },
        content_type="multipart/form-data",
    )
    assert set(os.listdir(upload_dir)) == before

    svc_id = create_service(db_ctx, actors["seller"]["id"], actors["categories"]["design"])
    client.post(
        f"/services/{svc_id}/edit",
        data={
            "title": "x",
            "description": "too short",
            "price": "-5",
            "category_id": str(actors["categories"]["design"]),
            "image_file": (_tiny_png(), "bad_edit.png"),
        },
        content_type="multipart/form-data",
    )
    assert set(os.listdir(upload_dir)) == before

    client.post(
        "/portfolio/add",
        data={"title": "", "image_file": (_tiny_png(), "bad_port.png")},
        content_type="multipart/form-data",
    )
    assert set(os.listdir(upload_dir)) == before


def test_unauthorized_and_cancelled_order_messages_blocked_without_orphan_uploads(app, client, db_ctx, actors):
    upload_dir = app.config["UPLOAD_FOLDER"]
    svc_id = create_service(db_ctx, actors["seller"]["id"], actors["categories"]["design"])

    login(client, actors["buyer"]["email"], actors["buyer"]["password"])
    r = client.post(
        f"/services/{svc_id}/place-order",
        data={"payment_method": "upi"},
        follow_redirects=False,
    )
    oid = int(r.headers["Location"].rstrip("/").split("/")[-1])

    # Unrelated buyer2 cannot upload attachment onto buyer's order or nonexistent order
    login(client, actors["buyer2"]["email"], actors["buyer2"]["password"])
    before = set(os.listdir(upload_dir))
    client.post(
        "/orders/99999/message",
        data={"content": "nope", "attachment": (_tiny_png(), "no1.png")},
        content_type="multipart/form-data",
    )
    client.post(
        f"/orders/{oid}/message",
        data={"content": "nope", "attachment": (_tiny_png(), "no2.png")},
        content_type="multipart/form-data",
    )
    assert set(os.listdir(upload_dir)) == before

    # Buyer cancels order, then cannot send message or upload attachment
    login(client, actors["buyer"]["email"], actors["buyer"]["password"])
    client.post(f"/orders/{oid}/update-status", data={"status": "cancelled"})
    client.post(
        f"/orders/{oid}/message",
        data={"content": "after cancel", "attachment": (_tiny_png(), "no3.png")},
        content_type="multipart/form-data",
    )
    assert set(os.listdir(upload_dir)) == before
    with db_ctx() as db:
        assert db.execute("SELECT COUNT(*) FROM messages WHERE order_id=?", (oid,)).fetchone()[0] == 0


def test_closed_inquiry_rejects_new_messages(client, db_ctx, actors):
    svc_id = create_service(db_ctx, actors["seller"]["id"], actors["categories"]["design"])
    login(client, actors["buyer"]["email"], actors["buyer"]["password"])
    client.post(f"/services/{svc_id}/inquire", data={"message": "First question"})
    with db_ctx() as db:
        inq_id = db.execute("SELECT id FROM inquiries WHERE service_id=?", (svc_id,)).fetchone()["id"]

    # Placing an order closes the inquiry
    client.post(f"/services/{svc_id}/place-order", data={"payment_method": "upi"})
    client.post(f"/inquiries/{inq_id}/message", data={"message": "Message after close"})
    with db_ctx() as db:
        assert db.execute("SELECT COUNT(*) FROM messages WHERE inquiry_id=?", (inq_id,)).fetchone()[0] == 1


def test_invalid_payment_preserves_package_and_order_uses_package_delivery(client, db_ctx, actors):
    packages = [
        {"tier": "basic", "title": "Basic", "price": 2500, "delivery_days": 2, "description": "b"},
        {"tier": "premium", "title": "Premium", "price": 9500, "delivery_days": 7, "description": "p"},
    ]
    svc_id = create_service(db_ctx, actors["seller"]["id"], actors["categories"]["design"], price=2500, delivery_days=2, packages=packages)
    login(client, actors["buyer"]["email"], actors["buyer"]["password"])

    bad_pay = client.post(
        f"/services/{svc_id}/place-order",
        data={"payment_method": "invalid_method", "package_idx": "1"},
        follow_redirects=False,
    )
    assert bad_pay.status_code == 302
    assert "package=1" in bad_pay.headers["Location"]

    ok_pay = client.post(
        f"/services/{svc_id}/place-order",
        data={"payment_method": "upi", "package_idx": "1"},
        follow_redirects=False,
    )
    oid = int(ok_pay.headers["Location"].rstrip("/").split("/")[-1])
    detail = client.get(f"/orders/{oid}").get_data(as_text=True)
    assert "9,500" in detail
    assert "const deliveryDays = 7;" in detail
    assert re.search(r"Package:\s*Premium\s*-\s*Premium", detail)
