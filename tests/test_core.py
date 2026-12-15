from datetime import timedelta
from models import DigitalID, MenuItem, Notice, Order, PickupSlot, User
from tests.conftest import extract_csrf, login_as
from utils import check_scam_risk, compute_deadline_info, compute_skill_match, utcnow


def test_healthz(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "ok"


def test_slot_capacity_enforcement_and_cancel(app, client):
    with app.app_context():
        slot = PickupSlot.query.filter_by(start_time="12:30").first()
        dosa = MenuItem.query.filter_by(name="Masala dosa").first()
        slot_id = slot.id
        dosa_id = dosa.id
        cap = slot.capacity

    login_as(client, "student@campus.test", "Student@123")

    # Fill all 10 capacity spots
    for _ in range(cap):
        scan_page = client.get("/bite/scan")
        csrf = extract_csrf(scan_page.data)
        client.post(
            "/bite/cart/add",
            data={"menu_item_id": dosa_id, "quantity": 1, "csrf_token": csrf},
            follow_redirects=True,
        )
        scan_page2 = client.get("/bite/scan")
        csrf2 = extract_csrf(scan_page2.data)
        resp = client.post(
            "/bite/order",
            data={"slot_id": slot_id, "csrf_token": csrf2},
            follow_redirects=True,
        )
        assert b"Order confirmed!" in resp.data

    # 11th order must fail server-side
    scan_page = client.get("/bite/scan")
    csrf = extract_csrf(scan_page.data)
    client.post(
        "/bite/cart/add",
        data={"menu_item_id": dosa_id, "quantity": 1, "csrf_token": csrf},
        follow_redirects=True,
    )
    scan_page2 = client.get("/bite/scan")
    csrf2 = extract_csrf(scan_page2.data)
    resp_full = client.post(
        "/bite/order",
        data={"slot_id": slot_id, "csrf_token": csrf2},
        follow_redirects=True,
    )
    assert b"is full" in resp_full.data

    with app.app_context():
        active_count = Order.query.filter(
            Order.slot_id == slot_id, Order.status != "Cancelled"
        ).count()
        assert active_count == cap
        first_order_id = Order.query.filter_by(slot_id=slot_id).first().id

    # Cancel first order -> frees slot so another order succeeds
    order_page = client.get(f"/bite/order/{first_order_id}")
    cancel_csrf = extract_csrf(order_page.data)
    cancel_resp = client.post(
        f"/bite/order/{first_order_id}/cancel",
        data={"csrf_token": cancel_csrf},
        follow_redirects=True,
    )
    assert b"cancelled" in cancel_resp.data.lower()

    scan_page3 = client.get("/bite/scan")
    csrf3 = extract_csrf(scan_page3.data)
    resp_ok = client.post(
        "/bite/order",
        data={"slot_id": slot_id, "csrf_token": csrf3},
        follow_redirects=True,
    )
    assert b"Order confirmed!" in resp_ok.data


def test_role_access_and_ownership(app, client):
    login_as(client, "student@campus.test", "Student@123")

    # Student blocked from staff/admin/officer routes
    for path in ("/bite/staff", "/hub/new", "/one/admin/certificates", "/intern/officer", "/admin/users"):
        assert client.get(path).status_code == 403

    # Student cannot view Pending internship
    from models import Internship
    with app.app_context():
        pending_intern = Internship.query.filter_by(status="Pending").first()
        assert pending_intern is not None
        pending_id = pending_intern.id
    assert client.get(f"/intern/{pending_id}").status_code == 403

    # Log out first using CSRF from dashboard, then test self-registration rejects privileged role
    dash_page = client.get("/dashboard")
    logout_csrf = extract_csrf(dash_page.data)
    client.post("/logout", data={"csrf_token": logout_csrf}, follow_redirects=True)

    reg_page2 = client.get("/register")
    reg_csrf2 = extract_csrf(reg_page2.data)
    bad_reg = client.post(
        "/register",
        data={
            "name": "Evil Admin",
            "email": "evil@campus.test",
            "password": "Password@123",
            "role": "admin",
            "csrf_token": reg_csrf2,
        },
    )
    assert bad_reg.status_code == 400


def test_skill_match_and_scam_checker():
    m = compute_skill_match("html, css", "html, css, javascript")
    assert m["score"] == 67
    assert m["matched"] == ["html", "css"]
    assert m["missing"] == ["javascript"]

    empty_m = compute_skill_match("python", "")
    assert empty_m["score"] is None

    flags = check_scam_risk(
        company="QuickCash",
        title="Intern",
        description="Pay a registration fee of Rs 500 to join via WhatsApp only.",
        stipend="₹150000/month",
        contact_email="quickcash@gmail.com",
        company_website="",
    )
    assert len(flags) >= 4


def test_deadline_countdown_and_ics_export(app, client):
    now = utcnow()
    future_info = compute_deadline_info(now + timedelta(days=3, hours=1), now=now)
    assert future_info["label"] == "3 days left"
    assert not future_info["is_overdue"]

    past_info = compute_deadline_info(now - timedelta(days=2), now=now)
    assert past_info["is_overdue"]
    assert "Overdue" in past_info["label"]

    login_as(client, "student@campus.test", "Student@123")
    with app.app_context():
        notice_id = Notice.query.first().id

    ics_resp = client.get(f"/hub/notice/{notice_id}/calendar.ics")
    assert ics_resp.status_code == 200
    assert "text/calendar" in ics_resp.content_type
    assert b"BEGIN:VCALENDAR" in ics_resp.data
    assert b"END:VCALENDAR" in ics_resp.data


def test_qr_token_opacity_and_verification_access(app, client):
    with app.app_context():
        student = User.query.filter_by(email="student@campus.test").first()
        did = DigitalID.query.filter_by(user_id=student.id).first()
        token = did.qr_token
        # Opaque token must not leak PII
        assert student.name not in token
        assert student.student_id not in token
        assert student.email not in token
        assert student.department not in token

    # Student cannot open verify endpoint
    login_as(client, "student@campus.test", "Student@123")
    qr_png = client.get("/one/id/qr.png")
    assert qr_png.status_code == 200
    assert qr_png.data.startswith(b"\x89PNG")
    assert client.get(f"/one/verify/{token}").status_code == 403

    # Faculty CAN open verify endpoint and sees identity without fee records
    id_page = client.get("/one/id")
    csrf = extract_csrf(id_page.data)
    client.post("/logout", data={"csrf_token": csrf})

    login_as(client, "faculty@campus.test", "Faculty@123")
    verify_resp = client.get(f"/one/verify/{token}")
    assert verify_resp.status_code == 200
    assert b"Ananya Menon" in verify_resp.data
    assert b"Tuition Fee" not in verify_resp.data
    assert b"12500" not in verify_resp.data
