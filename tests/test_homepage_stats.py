import re

from conftest import create_service


def _insert_order(db_ctx, service_id, buyer_id, seller_id, status, price=3000, idx=0):
    with db_ctx() as db:
        db.execute(
            """INSERT INTO orders
               (service_id, buyer_id, seller_id, status, payment_method, payment_ref, total_price)
               VALUES (?, ?, ?, ?, 'upi', ?, ?)""",
            (service_id, buyer_id, seller_id, status, f"DEMO{1000 + idx}", price),
        )


def _insert_completed_order_and_review(db_ctx, service_id, buyer_id, seller_id, rating, idx=0):
    _insert_order(db_ctx, service_id, buyer_id, seller_id, "completed", idx=idx)
    with db_ctx() as db:
        db.execute(
            "INSERT INTO reviews (service_id, reviewer_id, rating, comment) VALUES (?, ?, ?, 'solid work')",
            (service_id, buyer_id, rating),
        )


def _extract_stats(html):
    return re.findall(r'<span class="fh-stat-num"[^>]*>([^<]+)</span>', html)


def test_empty_orders_and_reviews(client, db_ctx, actors):
    create_service(db_ctx, actors["seller"]["id"], actors["categories"]["design"])
    html = client.get("/").get_data(as_text=True)
    stats = _extract_stats(html)

    assert stats[0] == "1"
    assert stats[1] == "1"
    assert stats[2] == "0 completed"
    assert stats[3] == "No ratings yet"
    assert 'data-empty-stat="true"' in html
    assert "4.9" not in html
    assert "10,000+" not in html
    assert "1+" not in html
    assert "Service Listed" in html
    assert "Active Seller" in html


def test_one_pending_order(client, db_ctx, actors):
    svc_id = create_service(db_ctx, actors["seller"]["id"], actors["categories"]["design"])
    _insert_order(db_ctx, svc_id, actors["buyer"]["id"], actors["seller"]["id"], "pending")
    html = client.get("/").get_data(as_text=True)
    stats = _extract_stats(html)

    with db_ctx() as db:
        expected = db.execute("SELECT COUNT(*) FROM orders WHERE status='completed'").fetchone()[0]
    assert expected == 0
    assert stats[2] == "0 completed"
    assert stats[3] == "No ratings yet"


def test_all_five_statuses_count_only_completed(client, db_ctx, actors):
    svc_id = create_service(db_ctx, actors["seller"]["id"], actors["categories"]["design"])
    for idx, status in enumerate(["pending", "active", "revision_requested", "cancelled", "completed"]):
        _insert_order(db_ctx, svc_id, actors["buyer"]["id"], actors["seller"]["id"], status, idx=idx)
    html = client.get("/").get_data(as_text=True)
    stats = _extract_stats(html)

    with db_ctx() as db:
        expected = db.execute("SELECT COUNT(*) FROM orders WHERE status='completed'").fetchone()[0]
    assert expected == 1
    assert stats[2] == "1 completed"


def test_one_completed_one_cancelled(client, db_ctx, actors):
    svc_id = create_service(db_ctx, actors["seller"]["id"], actors["categories"]["design"])
    _insert_order(db_ctx, svc_id, actors["buyer"]["id"], actors["seller"]["id"], "completed", idx=1)
    _insert_order(db_ctx, svc_id, actors["buyer"]["id"], actors["seller"]["id"], "cancelled", idx=2)
    html = client.get("/").get_data(as_text=True)
    stats = _extract_stats(html)

    assert stats[2] == "1 completed"


def test_one_eligible_buyer_rates_4(client, db_ctx, actors):
    svc_id = create_service(db_ctx, actors["seller"]["id"], actors["categories"]["design"])
    _insert_completed_order_and_review(db_ctx, svc_id, actors["buyer"]["id"], actors["seller"]["id"], 4, idx=1)
    html = client.get("/").get_data(as_text=True)
    stats = _extract_stats(html)

    with db_ctx() as db:
        avg = db.execute("SELECT AVG(rating) FROM reviews").fetchone()[0]
    assert avg == 4.0
    assert stats[2] == "1 completed"
    assert stats[3] == "4.0 out of 5"
    assert "(1 review)" in html


def test_two_eligible_buyers_rate_4_and_5(client, db_ctx, actors):
    svc_id = create_service(db_ctx, actors["seller"]["id"], actors["categories"]["design"])
    _insert_completed_order_and_review(db_ctx, svc_id, actors["buyer"]["id"], actors["seller"]["id"], 4, idx=1)
    _insert_completed_order_and_review(db_ctx, svc_id, actors["buyer2"]["id"], actors["seller"]["id"], 5, idx=2)
    html = client.get("/").get_data(as_text=True)
    stats = _extract_stats(html)

    with db_ctx() as db:
        avg = db.execute("SELECT AVG(rating) FROM reviews").fetchone()[0]
    assert avg == 4.5
    assert stats[2] == "2 completed"
    assert stats[3] == "4.5 out of 5"
    assert "(2 reviews)" in html


def test_empty_stat_skips_animation_attribute(client):
    html = client.get("/").get_data(as_text=True)
    # The empty average rating span must not have data-count-target.
    empty_span = re.search(r'<span[^>]*>No ratings yet</span>', html)
    assert empty_span is not None
    assert "data-count-target" not in empty_span.group(0)
