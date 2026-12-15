from datetime import timedelta
import re

from models import CertificateRequest, DigitalID, Internship, MenuItem, Notice, Order, PickupSlot
from tests.conftest import extract_csrf, login_as
from utils import utcnow


def _logout(client):
    dash = client.get("/dashboard")
    csrf = extract_csrf(dash.data)
    client.post("/logout", data={"csrf_token": csrf}, follow_redirects=True)


def test_acceptance_1_campushub_faculty_to_student_ics_and_complete(app, client):
    # Faculty publishes an Exam notice for CSE Sem 5
    login_as(client, "faculty@campus.test", "Faculty@123")
    new_page = client.get("/hub/new")
    csrf = extract_csrf(new_page.data)
    deadline_str = (utcnow() + timedelta(days=4)).strftime("%Y-%m-%dT%H:%M")
    pub_resp = client.post(
        "/hub/new",
        data={
            "title": "CSE Sem 5 Lab Exam Schedule",
            "category": "Exam",
            "priority": "Urgent",
            "department": "CSE",
            "semester": "5",
            "deadline": deadline_str,
            "source_url": "https://example.edu/lab-exam",
            "body": "Report to Lab 2 at 9:30 AM.",
            "csrf_token": csrf,
        },
        follow_redirects=True,
    )
    assert b"CSE Sem 5 Lab Exam Schedule" in pub_resp.data
    _logout(client)

    # CSE Sem 5 student sees countdown, downloads .ics, and marks completed
    login_as(client, "student@campus.test", "Student@123")
    hub_resp = client.get("/hub/")
    assert b"CSE Sem 5 Lab Exam Schedule" in hub_resp.data
    assert b"days left" in hub_resp.data or b"day left" in hub_resp.data

    with app.app_context():
        notice = Notice.query.filter_by(title="CSE Sem 5 Lab Exam Schedule").first()
        nid = notice.id

    ics_resp = client.get(f"/hub/notice/{nid}/calendar.ics")
    assert ics_resp.status_code == 200
    assert b"SUMMARY:CSE Sem 5 Lab Exam Schedule" in ics_resp.data

    detail_page = client.get(f"/hub/notice/{nid}")
    task_csrf = extract_csrf(detail_page.data)
    comp_resp = client.post(
        f"/hub/notice/{nid}/task",
        data={"action": "complete", "csrf_token": task_csrf},
        follow_redirects=True,
    )
    assert b"Completed" in comp_resp.data


def test_acceptance_2_campusbite_order_full_slot_and_live_json_ready(app, client):
    with app.app_context():
        dosa = MenuItem.query.filter_by(name="Masala dosa").first()
        slot = PickupSlot.query.filter_by(start_time="12:30").first()
        dosa_id, slot_id, cap = dosa.id, slot.id, slot.capacity

    # Student orders Masala dosa for 12:30 slot
    login_as(client, "student@campus.test", "Student@123")
    scan1 = client.get("/bite/scan")
    client.post(
        "/bite/cart/add",
        data={"menu_item_id": dosa_id, "quantity": 1, "csrf_token": extract_csrf(scan1.data)},
        follow_redirects=True,
    )
    scan2 = client.get("/bite/scan")
    order_resp = client.post(
        "/bite/order",
        data={"slot_id": slot_id, "csrf_token": extract_csrf(scan2.data)},
        follow_redirects=True,
    )
    assert b"Pay at counter" in order_resp.data

    with app.app_context():
        order = Order.query.order_by(Order.id.desc()).first()
        oid = order.id
        token = order.token
    assert token.encode() in order_resp.data
    _logout(client)

    # Canteen staff fills remaining capacity via walk-ins and moves student order to Ready
    login_as(client, "canteen@campus.test", "Canteen@123")
    for i in range(cap - 1):
        staff_page = client.get("/bite/staff")
        client.post(
            "/bite/staff/walkin",
            data={
                "customer_name": f"Walkin {i}",
                "slot_id": slot_id,
                "menu_item_id": dosa_id,
                "quantity": 1,
                "csrf_token": extract_csrf(staff_page.data),
            },
            follow_redirects=True,
        )

    # Slot now shows Full on /bite/scan
    full_scan = client.get("/bite/scan")
    assert b"Full (10/10)" in full_scan.data

    # Move student order to Ready
    staff_page2 = client.get("/bite/staff")
    client.post(
        f"/bite/staff/order/{oid}/status",
        data={"status": "Ready", "csrf_token": extract_csrf(staff_page2.data)},
        follow_redirects=True,
    )
    _logout(client)

    # Student polling JSON endpoint receives Ready without page refresh
    login_as(client, "student@campus.test", "Student@123")
    poll_resp = client.get(f"/bite/api/order/{oid}/status")
    assert poll_resp.status_code == 200
    assert poll_resp.get_json()["status"] == "Ready"


def test_acceptance_3_campusone_bonafide_approval_and_notifications(app, client):
    login_as(client, "student@campus.test", "Student@123")
    form_page = client.get("/one/certificates/new")
    resp = client.post(
        "/one/certificates/new",
        data={
            "cert_type": "Bonafide",
            "purpose": "Hackathon travel verification",
            "csrf_token": extract_csrf(form_page.data),
        },
        follow_redirects=True,
    )
    assert b"Submitted" in resp.data
    with app.app_context():
        req = CertificateRequest.query.filter_by(purpose="Hackathon travel verification").first()
        req_id = req.id
        app_id = req.application_id
    _logout(client)

    login_as(client, "admin@campus.test", "Admin@123")
    admin_page = client.get("/one/admin/certificates")
    client.post(
        f"/one/admin/certificates/{req_id}/update",
        data={"status": "Approved", "remarks": "Verified", "csrf_token": extract_csrf(admin_page.data)},
        follow_redirects=True,
    )
    admin_page2 = client.get("/one/admin/certificates")
    client.post(
        f"/one/admin/certificates/{req_id}/update",
        data={"status": "Ready for Collection", "remarks": "Collect at counter", "csrf_token": extract_csrf(admin_page2.data)},
        follow_redirects=True,
    )
    _logout(client)

    login_as(client, "student@campus.test", "Student@123")
    one_page = client.get("/one/")
    assert b"Ready for Collection" in one_page.data
    assert app_id.encode() in one_page.data
    assert b"Ready for Collection" in one_page.data


def test_acceptance_4_campusone_digital_id_and_verify_boundary(app, client):
    login_as(client, "student@campus.test", "Student@123")
    id_page = client.get("/one/id")
    assert b"Demonstration only" in id_page.data
    m = re.search(r"/one/verify/([A-Za-z0-9_-]+)", id_page.data.decode("utf-8"))
    assert m, "Verify URL not found on Digital ID page"
    verify_path = m.group(0)

    # Student cannot access verify endpoint
    assert client.get(verify_path).status_code == 403
    _logout(client)

    # Faculty can verify and no fee data is exposed
    login_as(client, "faculty@campus.test", "Faculty@123")
    v_resp = client.get(verify_path)
    assert v_resp.status_code == 200
    assert b"VALID" in v_resp.data
    assert b"Ananya Menon" in v_resp.data
    assert b"Tuition Fee" not in v_resp.data


def test_acceptance_5_interntrust_scam_checker_officer_match_apply(app, client):
    login_as(client, "recruiter@campus.test", "Recruiter@123")
    post_page = client.get("/intern/new")
    client.post(
        "/intern/new",
        data={
            "company": "ShadyCo",
            "title": "Suspicious Fee Intern",
            "company_website": "",
            "contact_email": "shady@gmail.com",
            "required_skills": "python",
            "eligible_branches": "CSE",
            "stipend": "Rs 5000",
            "duration": "1 Month",
            "location": "Remote",
            "description": "Pay registration fee of Rs 500 to apply.",
            "csrf_token": extract_csrf(post_page.data),
        },
        follow_redirects=True,
    )
    _logout(client)

    login_as(client, "placement@campus.test", "Placement@123")
    off_page = client.get("/intern/officer")
    assert b"Suspicious Fee Intern" in off_page.data
    assert b"registration fee" in off_page.data
    with app.app_context():
        shady = Internship.query.filter_by(title="Suspicious Fee Intern").first()
        shady_id = shady.id

    client.post(
        f"/intern/officer/{shady_id}/review",
        data={
            "decision": "Rejected",
            "review_note": "Demands upfront fee",
            "csrf_token": extract_csrf(off_page.data),
        },
        follow_redirects=True,
    )
    _logout(client)

    login_as(client, "student@campus.test", "Student@123")
    feed = client.get("/intern/")
    assert b"College-reviewed" in feed.data
    assert b"Skill overlap: 67%" in feed.data
    assert b"Suspicious Fee Intern" not in feed.data

    with app.app_context():
        web_intern = Internship.query.filter_by(title="Web Development Intern").first()
        wid = web_intern.id

    detail = client.get(f"/intern/{wid}")
    apply_resp = client.post(
        f"/intern/{wid}/apply",
        data={"csrf_token": extract_csrf(detail.data)},
        follow_redirects=True,
    )
    assert b"Applied" in apply_resp.data


def test_acceptance_6_admin_unified_dashboard_counts(client):
    login_as(client, "admin@campus.test", "Admin@123")
    dash = client.get("/dashboard")
    assert dash.status_code == 200
    for heading in (
        b"CampusBite Orders",
        b"CampusHub Notices",
        b"CampusOne Requests",
        b"InternTrust Listings",
        b"Total Platform Accounts",
    ):
        assert heading in dash.data
