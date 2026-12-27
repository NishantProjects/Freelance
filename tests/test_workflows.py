import io

from conftest import create_service, login


def _tiny_png():
    return io.BytesIO(
        b"\x89PNG\r\n\x1a\n"
        b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
        b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0"
        b"\x00\x00\x00\x00IEND\xaeB`\x82"
    )


def test_signup_login_and_role_restrictions(client, actors):
    # Register new buyer
    r = client.post(
        "/signup",
        data={"name": "New Buyer", "email": "newbuyer@example.invalid", "password": "password123", "role": "buyer"},
        follow_redirects=False,
    )
    assert r.status_code == 302

    # Buyer blocked from seller & admin routes
    assert client.get("/post-service").status_code == 302
    assert client.get("/my-services").status_code == 302
    assert client.get("/admin").status_code == 302

    # Bad login fails cleanly
    client.get("/logout")
    bad = client.post("/login", data={"email": "newbuyer@example.invalid", "password": "wrong"})
    assert bad.status_code == 200
    assert b"Invalid email or password" in bad.data

    # Good login succeeds
    ok = login(client, "newbuyer@example.invalid", "password123")
    assert ok.status_code == 302

    # Seller blocked from admin
    login(client, actors["seller"]["email"], actors["seller"]["password"])
    assert client.get("/post-service").status_code == 200
    assert client.get("/admin").status_code == 302

    # Admin can access /admin and cannot ban self
    login(client, actors["admin"]["email"], actors["admin"]["password"])
    assert client.get("/admin").status_code == 200
    client.post(f"/admin/users/{actors['admin']['id']}/ban", data={"action": "ban"})
    assert client.get("/admin").status_code == 200


def test_seller_listing_upload_validation_search_and_budget(client, db_ctx, actors):
    login(client, actors["seller"]["email"], actors["seller"]["password"])
    # Reject invalid javascript: image URL
    r_bad_url = client.post(
        "/post-service",
        data={
            "title": "Valid Service Title",
            "description": "A description with more than twenty characters.",
            "price": "2500",
            "delivery_days": "4",
            "category_id": str(actors["categories"]["design"]),
            "image_url": "javascript:alert(1)",
        },
    )
    assert r_bad_url.status_code == 200
    assert b"Image URL must start" in r_bad_url.data

    # Create listing with real PNG upload stored in configured UPLOAD_FOLDER
    r = client.post(
        "/post-service",
        data={
            "title": "Brand Identity Starter Kit",
            "description": "Includes logo variations, palette, and typography guide.",
            "price": "5000",
            "delivery_days": "4",
            "category_id": str(actors["categories"]["design"]),
            "tags": "brand, logo",
            "image_file": (_tiny_png(), "sample.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    assert r.status_code == 302
    svc_id = int(r.headers["Location"].rstrip("/").split("/")[-1])

    with db_ctx() as db:
        img_url = db.execute("SELECT image_url FROM services WHERE id=?", (svc_id,)).fetchone()["image_url"]
    assert img_url.startswith("/uploads/")
    img_resp = client.get(img_url)
    assert img_resp.status_code == 200
    assert img_resp.headers.get("X-Content-Type-Options") == "nosniff"

    # Reject bad edit_service data
    client.post(
        f"/services/{svc_id}/edit",
        data={"title": "", "description": "short", "price": "-100", "delivery_days": "-2", "category_id": "1"},
    )
    with db_ctx() as db:
        row = db.execute("SELECT title, price, delivery_days FROM services WHERE id=?", (svc_id,)).fetchone()
    assert row["title"] == "Brand Identity Starter Kit"
    assert row["price"] == 5000
    assert row["delivery_days"] == 4

    # Search and budget filter
    assert "Brand Identity Starter Kit" in client.get("/browse?search=Identity&min_price=4000&max_price=6000").get_data(as_text=True)
    assert "Brand Identity Starter Kit" not in client.get("/browse?search=Identity&min_price=6000").get_data(as_text=True)


def test_saved_services_saved_search_notifications_and_recommendations(client, db_ctx, actors):
    design_id = actors["categories"]["design"]
    dev_id = actors["categories"]["development"]

    # Create 14 high-view listings in development so recommendations tests category preference broadly.
    for i in range(14):
        create_service(db_ctx, actors["seller"]["id"], dev_id, title=f"Dev Popular {i}", view_count=500 + i)
    target_design = create_service(db_ctx, actors["seller"]["id"], design_id, title="Saved Design Item", view_count=10)
    create_service(db_ctx, actors["seller"]["id"], design_id, title="Other Design Item", view_count=200)

    login(client, actors["buyer"]["email"], actors["buyer"]["password"])
    # Save non-existent service is rejected
    client.post("/services/999999/save")
    with db_ctx() as db:
        assert db.execute("SELECT COUNT(*) FROM saved_services").fetchone()[0] == 0

    # Save valid design service
    client.post(f"/services/{target_design}/save")
    assert "Saved Design Item" in client.get("/saved").get_data(as_text=True)

    # Recommendations should favour the saved category (design), not necessarily the lowest-view item
    rec_html = client.get("/recommendations").get_data(as_text=True)
    assert "Other Design Item" in rec_html
    assert "Dev Popular 13" not in rec_html

    # Saved search triggers notification when seller posts matching listing
    client.post("/save_search", data={"query": "Brochure", "category": "design", "label": "Brochure alert"})
    login(client, actors["seller"]["email"], actors["seller"]["password"])
    client.post(
        "/post-service",
        data={
            "title": "Modern Brochure Layout",
            "description": "Print-ready brochure design with editable source file.",
            "price": "3500",
            "delivery_days": "3",
            "category_id": str(design_id),
        },
    )
    login(client, actors["buyer"]["email"], actors["buyer"]["password"])
    notifs_html = client.get("/notifications").get_data(as_text=True)
    assert "New Service Matches Your Search" in notifs_html
    assert "Modern Brochure Layout" in notifs_html


def test_full_order_lifecycle_packages_milestones_csv_and_review_rules(client, db_ctx, actors):
    packages = [
        {"tier": "basic", "title": "Starter", "price": 2000, "delivery_days": 2, "description": "Basic"},
        {"tier": "premium", "title": "Complete", "price": 8500, "delivery_days": 6, "description": "Full"},
    ]
    svc_id = create_service(db_ctx, actors["seller"]["id"], actors["categories"]["design"], title="=Formula Logo", price=3000, packages=packages)

    # Seller cannot self-order even via direct POST
    login(client, actors["seller"]["email"], actors["seller"]["password"])
    client.post(f"/services/{svc_id}/place-order", data={"payment_method": "upi"})
    with db_ctx() as db:
        assert db.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0

    # Buyer selects premium package in checkout and places demo order
    login(client, actors["buyer"]["email"], actors["buyer"]["password"])
    chk = client.get(f"/services/{svc_id}/checkout?package=1").get_data(as_text=True)
    assert "8,500" in chk
    r = client.post(
        f"/services/{svc_id}/place-order",
        data={"payment_method": "card", "package_idx": "1", "notes": "Clean vector"},
        follow_redirects=False,
    )
    assert r.status_code == 302
    order_id = int(r.headers["Location"].rstrip("/").split("/")[-1])

    with db_ctx() as db:
        order = db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
    assert order["total_price"] == 8500
    assert order["package_id"] == 1
    assert order["payment_ref"].startswith("DEMO")
    assert order["status"] == "pending"

    # Cannot delete service that has an order (must not 500)
    login(client, actors["seller"]["email"], actors["seller"]["password"])
    del_resp = client.post(f"/services/{svc_id}/delete", follow_redirects=False)
    assert del_resp.status_code == 302

    # Seller accepts pending order, adds and completes milestone, CANNOT unilaterally complete order
    client.post(f"/orders/{order_id}/update-status", data={"status": "active"})
    client.post(f"/orders/{order_id}/milestones", data={"title": "Initial concepts"})
    with db_ctx() as db:
        ms_id = db.execute("SELECT id FROM order_milestones WHERE order_id=?", (order_id,)).fetchone()["id"]
    client.post(f"/orders/{order_id}/milestones/{ms_id}/complete")
    client.post(f"/orders/{order_id}/update-status", data={"status": "completed"})
    with db_ctx() as db:
        assert db.execute("SELECT status FROM orders WHERE id=?", (order_id,)).fetchone()["status"] == "active"

    # Buyer cannot review before completion
    login(client, actors["buyer"]["email"], actors["buyer"]["password"])
    client.post(f"/services/{svc_id}/review", data={"rating": "5", "comment": "Too early"})
    with db_ctx() as db:
        assert db.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 0

    # Buyer requests revision -> seller sees Resubmit button and resubmits -> buyer completes
    client.post(f"/orders/{order_id}/request-revision", data={"notes": "Adjust font weight"})
    assert "Revision Requested" in client.get("/orders").get_data(as_text=True)

    login(client, actors["seller"]["email"], actors["seller"]["password"])
    assert "Resubmit Work" in client.get(f"/orders/{order_id}").get_data(as_text=True)
    client.post(f"/orders/{order_id}/update-status", data={"status": "active"})

    login(client, actors["buyer"]["email"], actors["buyer"]["password"])
    client.post(f"/orders/{order_id}/update-status", data={"status": "completed"})

    # Buyer can now review once; second review blocked
    client.post(f"/services/{svc_id}/review", data={"rating": "5", "comment": "Great demo"})
    client.post(f"/services/{svc_id}/review", data={"rating": "1", "comment": "Duplicate attempt"})
    with db_ctx() as db:
        rows = db.execute("SELECT rating FROM reviews WHERE service_id=?", (svc_id,)).fetchall()
    assert [r["rating"] for r in rows] == [5]

    # CSV export neutralizes formula injection
    csv_resp = client.get("/orders/export")
    assert csv_resp.status_code == 200
    assert "'=Formula Logo" in csv_resp.get_data(as_text=True)

    # Second pending order can be cancelled
    r2 = client.post(
        f"/services/{svc_id}/place-order",
        data={"payment_method": "upi"},
        follow_redirects=False,
    )
    oid2 = int(r2.headers["Location"].rstrip("/").split("/")[-1])
    client.post(f"/orders/{oid2}/update-status", data={"status": "cancelled"})
    with db_ctx() as db:
        assert db.execute("SELECT status FROM orders WHERE id=?", (oid2,)).fetchone()["status"] == "cancelled"


def test_inquiry_custom_offer_vs_buyer_request_proposal(client, db_ctx, actors):
    svc_id = create_service(db_ctx, actors["seller"]["id"], actors["categories"]["writing"], title="Blog Writing Pack", price=2000)

    # 1. Inquiry -> Custom offer -> Accept creates pending order at agreed price
    login(client, actors["buyer"]["email"], actors["buyer"]["password"])
    client.post(f"/services/{svc_id}/inquire", data={"message": "Can you write 5 posts?"})
    with db_ctx() as db:
        inq_id = db.execute("SELECT id FROM inquiries WHERE service_id=?", (svc_id,)).fetchone()["id"]

    login(client, actors["seller"]["email"], actors["seller"]["password"])
    client.post(f"/inquiries/{inq_id}/offer", data={"price": "6750", "delivery_days": "5", "description": "5 articles"})
    with db_ctx() as db:
        offer_id = db.execute("SELECT id FROM custom_offers WHERE inquiry_id=?", (inq_id,)).fetchone()["id"]

    login(client, actors["buyer"]["email"], actors["buyer"]["password"])
    client.post(f"/custom-offers/{offer_id}/accept")
    with db_ctx() as db:
        orders = db.execute("SELECT status, total_price, payment_method FROM orders").fetchall()
    assert len(orders) == 1
    assert orders[0]["status"] == "pending"
    assert orders[0]["total_price"] == 6750
    assert orders[0]["payment_method"] == "custom_offer"

    # Declining an already-accepted offer is rejected
    client.post(f"/custom-offers/{offer_id}/decline")
    with db_ctx() as db:
        assert db.execute("SELECT status FROM custom_offers WHERE id=?", (offer_id,)).fetchone()["status"] == "accepted"

    # 2. Buyer Request -> Proposal -> Accept closes request without creating an order
    client.post(
        "/buyer-requests",
        data={"title": "Invalid Cat", "description": "Valid long description for this test request.", "budget": "1000", "category_id": "999999"},
    )
    client.post(
        "/buyer-requests",
        data={
            "title": "Need product descriptions",
            "description": "Looking for ten concise product descriptions for a demo store.",
            "budget": "4000",
            "category_id": str(actors["categories"]["writing"]),
        },
    )
    with db_ctx() as db:
        req_id = db.execute("SELECT id FROM buyer_requests").fetchone()["id"]

    login(client, actors["seller"]["email"], actors["seller"]["password"])
    client.post(f"/buyer-requests/{req_id}", data={"message": "I can help", "price": "3800", "delivery_days": "4"})
    with db_ctx() as db:
        prop_id = db.execute("SELECT id FROM proposals WHERE request_id=?", (req_id,)).fetchone()["id"]

    login(client, actors["buyer"]["email"], actors["buyer"]["password"])
    client.post(f"/buyer-requests/{req_id}/proposals/{prop_id}/accept")
    with db_ctx() as db:
        req_status = db.execute("SELECT status FROM buyer_requests WHERE id=?", (req_id,)).fetchone()["status"]
        prop_status = db.execute("SELECT status FROM proposals WHERE id=?", (prop_id,)).fetchone()["status"]
        order_count = db.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    assert req_status == "closed"
    assert prop_status == "accepted"
    assert order_count == 1


def test_deleted_seller_services_hidden_from_public_browse(client, db_ctx, actors):
    svc_id = create_service(db_ctx, actors["seller"]["id"], actors["categories"]["design"], title="Disappearing Service")
    login(client, actors["seller"]["email"], actors["seller"]["password"])
    client.post("/account/delete")

    assert "Disappearing Service" not in client.get("/browse?search=Disappearing").get_data(as_text=True)
    assert client.get(f"/services/{svc_id}", follow_redirects=False).status_code == 302
