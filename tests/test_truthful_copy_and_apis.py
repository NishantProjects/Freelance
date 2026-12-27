from conftest import create_service, login


def test_homepage_and_checkout_disclose_portfolio_demo(client, db_ctx, actors):
    home = client.get("/").get_data(as_text=True)
    assert "Portfolio demo. Listings include sample data. Checkout is simulated and no money changes hands." in home
    assert "India's #1 Freelance Marketplace" not in home
    assert "10,000+" not in home
    assert "FreelanceHub Technologies Pvt. Ltd." not in home
    assert 'href="#"' not in home
    assert "Fictional example" in home

    svc_id = create_service(db_ctx, actors["seller"]["id"], actors["categories"]["design"], is_demo=1)
    assert "Sample" in home or "Sample Demo Listing" in client.get(f"/services/{svc_id}").get_data(as_text=True)

    login(client, actors["buyer"]["email"], actors["buyer"]["password"])
    checkout = client.get(f"/services/{svc_id}/checkout").get_data(as_text=True)
    assert "Portfolio demo. Listings include sample data. Checkout is simulated and no money changes hands." in checkout
    assert "Place demo order" in checkout
    assert "FreelanceHub Guarantee" not in checkout
    assert "We hold your payment" not in checkout


def test_help_login_signup_support_have_no_unsupported_claims(client):
    for path in ["/help", "/login", "/signup", "/support"]:
        html = client.get(path).get_data(as_text=True)
        for forbidden in [
            "256-bit",
            "SSL encryption",
            "5–7 business days",
            "2–3 business days",
            "support@freelancehub.in",
            "safety@freelancehub.in",
            "password123",
            "admin123",
            'href="#"',
        ]:
            assert forbidden not in html, f"{forbidden!r} still present on {path}"


def test_browse_renders_scripts_block_once(client, db_ctx, actors):
    create_service(db_ctx, actors["seller"]["id"], actors["categories"]["design"])
    html = client.get("/browse").get_data(as_text=True)
    assert html.count("function loadMore(") == 1
    assert html.count("let compareItems = [];") == 1


def test_suggest_price_is_deterministic_and_reports_basis(client, db_ctx, actors):
    cat_id = actors["categories"]["development"]
    r_empty_1 = client.get(f"/api/suggest-price?category={cat_id}").get_json()
    r_empty_2 = client.get(f"/api/suggest-price?category={cat_id}").get_json()
    assert r_empty_1 == r_empty_2
    assert r_empty_1["basis"] == "fallback_range"
    assert r_empty_1["sample_count"] == 0

    create_service(db_ctx, actors["seller"]["id"], cat_id, title="Dev Listing One", price=10000)
    create_service(db_ctx, actors["seller"]["id"], cat_id, title="Dev Listing Two", price=20000)
    r_db_1 = client.get(f"/api/suggest-price?category={cat_id}").get_json()
    r_db_2 = client.get(f"/api/suggest-price?category={cat_id}").get_json()
    assert r_db_1 == r_db_2
    assert r_db_1["basis"] == "database_average"
    assert r_db_1["sample_count"] == 2
    assert r_db_1["suggested"] == 15000
    assert r_db_1["min"] == 10000
    assert r_db_1["max"] == 20000

    # Non-integer category never crashes
    bad = client.get("/api/suggest-price?category=not-an-int")
    assert bad.status_code == 200
    assert bad.get_json()["basis"] == "fallback_range"


def test_auto_categorize_reports_keyword_scoring(client):
    res = client.get("/api/auto-categorize?title=Python+API+website&description=Flask+backend").get_json()
    assert res["slug"] == "development"
    assert res["method"] == "keyword_score"
    assert res["score"] >= 2


def test_chat_word_boundary_greeting_and_truthful_copy(client, db_ctx, actors):
    create_service(db_ctx, actors["seller"]["id"], actors["categories"]["design"], title="High Quality Logo Graphic")
    r_hi_word = client.post("/api/chat", json={"message": "I want a high quality graphic"}).get_json()
    assert "keyword matching" in r_hi_word["reply"].lower()
    assert "Hello!" not in r_hi_word["reply"]
    assert len(r_hi_word["services"]) == 1

    r_pay = client.post("/api/chat", json={"message": "How do I pay with card?"}).get_json()
    assert "simulated" in r_pay["reply"].lower()
    assert "256-bit" not in r_pay["reply"]

    r_ref = client.post("/api/chat", json={"message": "What about refunds?"}).get_json()
    assert "no real charges" in r_ref["reply"].lower()


def test_api_compare_excludes_unapproved_services(client, db_ctx, actors):
    live_id = create_service(db_ctx, actors["seller"]["id"], actors["categories"]["design"], title="Live Service", is_approved=1)
    hidden_id = create_service(db_ctx, actors["seller"]["id"], actors["categories"]["design"], title="Hidden Service", is_approved=0)
    data = client.get(f"/api/compare?ids={live_id},{hidden_id}").get_json()
    assert [row["id"] for row in data] == [live_id]
