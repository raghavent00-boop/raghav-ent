from app.reports import last_months
from test_phase1 import api, ok  # noqa: F401  (pytest fixture)
from test_phase2 import add_dc, setup_masters


def test_last_months_cross_the_year():
    assert last_months("2026-02") == ["2025-09", "2025-10", "2025-11", "2025-12", "2026-01", "2026-02"]
    assert last_months("2026-12")[0] == "2026-07"


def test_dashboard_trend_is_six_months_with_gaps_as_zero(api):
    jails, item = setup_masters(api)
    line = {"item_id": item["id"], "delivered": 2800, "accepted": 1800, "final": 2000, "purchase_rate": 80}
    ok(add_dc(api, jails, item, lines=[line]))  # 2026-11: sales 200000, bought 224000
    ok(add_dc(api, jails, item, date="2026-08-31"))  # no purchase rate: sales 180000, bought 0
    ok(add_dc(api, jails, item, date="2026-05-31"))  # before the window
    rice = ok(api.post("/api/items", json={"name": "RICE", "category": "ration", "unit": "KG", "gst_rate": 0,
                                           "rate": 100, "rate_from": "2026-04-01"}))  # Gat 1 uses its own items
    rline = {**line, "item_id": rice["id"]}
    ok(add_dc(api, jails, rice, ws="gat1", category="ration", date="2026-06-01", lines=[rline]))
    ok(add_dc(api, jails, rice, ws="gat1", category="ration", date="2026-12-01", lines=[rline]))  # after it

    months = ["2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11"]
    canteen = ok(api.get("/api/ws/canteen/dashboard?month=2026-11"))["trend"]
    assert canteen == [{"month": m, "sales": s, "bought": b} for m, s, b in
                       zip(months, (0, 0, 180000, 0, 0, 200000), (0, 0, 0, 0, 0, 224000))]
    overall = ok(api.get("/api/dashboard?month=2026-11"))["trend"]
    assert overall == [{"month": m, "sales": s, "bought": b} for m, s, b in
                       zip(months, (200000, 0, 180000, 0, 0, 200000), (224000, 0, 0, 0, 0, 224000))]
    # with no month asked, the window ends at the newest month with DCs
    assert ok(api.get("/api/ws/gat1/dashboard"))["trend"][-1] == {"month": "2026-12", "sales": 200000, "bought": 224000}
