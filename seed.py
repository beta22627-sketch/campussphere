from datetime import date, timedelta
import json

from extensions import db
from models import (
    Application,
    CertificateRequest,
    DigitalID,
    FeeRecord,
    Internship,
    MenuItem,
    Notice,
    NoticeHistory,
    Notification,
    PickupSlot,
    StudentProfile,
    User,
)
from utils import check_scam_risk, utcnow


def seed_database() -> None:
    """Populate fictional demonstration data idempotently on first run."""
    if User.query.first() is not None:
        return

    now = utcnow()
    today = date.today()

    # 1. Seed Users (7 core roles + 1 extra student)
    accounts = [
        {
            "name": "System Admin",
            "email": "admin@campus.test",
            "pw": "Admin@123",
            "role": "admin",
            "department": "Administration",
            "semester": None,
            "student_id": None,
        },
        {
            "name": "Ananya Menon",
            "email": "student@campus.test",
            "pw": "Student@123",
            "role": "student",
            "department": "CSE",
            "semester": 5,
            "student_id": "CS2024001",
        },
        {
            "name": "Rahul Nair",
            "email": "rahul.ece@campus.test",
            "pw": "Student@123",
            "role": "student",
            "department": "ECE",
            "semester": 5,
            "student_id": "EC2024014",
        },
        {
            "name": "Dr. Priya Varma",
            "email": "faculty@campus.test",
            "pw": "Faculty@123",
            "role": "faculty",
            "department": "CSE",
            "semester": None,
            "student_id": None,
        },
        {
            "name": "Ramesh Kumar",
            "email": "canteen@campus.test",
            "pw": "Canteen@123",
            "role": "canteen_staff",
            "department": "Canteen",
            "semester": None,
            "student_id": None,
        },
        {
            "name": "Meera Krishnan",
            "email": "accounts@campus.test",
            "pw": "Accounts@123",
            "role": "accounts_staff",
            "department": "Accounts",
            "semester": None,
            "student_id": None,
        },
        {
            "name": "Suresh Pillai",
            "email": "placement@campus.test",
            "pw": "Placement@123",
            "role": "placement_officer",
            "department": "Placement Cell",
            "semester": None,
            "student_id": None,
        },
        {
            "name": "Kiran Raj (TechNova)",
            "email": "recruiter@campus.test",
            "pw": "Recruiter@123",
            "role": "recruiter",
            "department": "External",
            "semester": None,
            "student_id": None,
        },
    ]

    users_by_email = {}
    for acc in accounts:
        u = User(
            name=acc["name"],
            email=acc["email"],
            role=acc["role"],
            department=acc["department"],
            semester=acc["semester"],
            student_id=acc["student_id"],
            is_active=True,
        )
        u.set_password(acc["pw"])
        db.session.add(u)
        users_by_email[acc["email"]] = u

    db.session.flush()

    student = users_by_email["student@campus.test"]
    student2 = users_by_email["rahul.ece@campus.test"]
    faculty = users_by_email["faculty@campus.test"]
    admin = users_by_email["admin@campus.test"]
    placement = users_by_email["placement@campus.test"]
    recruiter = users_by_email["recruiter@campus.test"]

    # Digital IDs for students
    for stu in (student, student2):
        db.session.add(DigitalID(user_id=stu.id, is_active=True))

    # 2. CampusBite Menu & Pickup Slots
    menu_items = [
        MenuItem(name="Kerala meals", price=50, is_available=True, category="Meals"),
        MenuItem(name="Masala dosa", price=40, is_available=True, category="Tiffin"),
        MenuItem(name="Porotta and curry", price=45, is_available=True, category="Meals"),
        MenuItem(name="Tea", price=10, is_available=True, category="Beverages"),
    ]
    db.session.add_all(menu_items)

    slots = [
        PickupSlot(date=today, start_time="12:30", capacity=10),
        PickupSlot(date=today, start_time="12:40", capacity=10),
        PickupSlot(date=today, start_time="12:50", capacity=10),
    ]
    db.session.add_all(slots)

    # 3. CampusHub Notices
    notice_exam = Notice(
        title="Semester 5 End-Semester Examination Registration",
        body=(
            "Fictional Demo Notice: All CSE Semester 5 students must complete their "
            "end-semester examination registration on the academic office counter before "
            "the deadline and retain the acknowledgement slip."
        ),
        category="Exam",
        department="CSE",
        semester=5,
        deadline=now + timedelta(days=3),
        source_url="https://example.edu/notices/cse-sem5-exam-reg",
        priority="Urgent",
        author_id=faculty.id,
        is_active=True,
    )
    notice_scholarship = Notice(
        title="State Merit Scholarship Renewal Window",
        body=(
            "Fictional Demo Notice: Eligible students across all departments may submit "
            "income and previous semester mark-sheet copies for scholarship renewal."
        ),
        category="Scholarship",
        department=None,
        semester=None,
        deadline=now + timedelta(days=6),
        source_url="https://example.edu/notices/merit-scholarship",
        priority="Normal",
        author_id=admin.id,
        is_active=True,
    )
    notice_hackathon = Notice(
        title="Campus Innovation Mini-Hack Orientation",
        body=(
            "Fictional Demo Notice: Join the orientation session in Seminar Hall B for "
            "team formation guidelines and demo evaluation rubrics."
        ),
        category="Event",
        department=None,
        semester=None,
        deadline=now + timedelta(days=1, hours=4),
        source_url="https://example.edu/events/minihack",
        priority="Normal",
        author_id=faculty.id,
        is_active=True,
    )
    db.session.add_all([notice_exam, notice_scholarship, notice_hackathon])
    db.session.flush()

    db.session.add(
        NoticeHistory(
            notice_id=notice_exam.id,
            change_summary="Initial notice published for CSE Semester 5.",
            changed_by=faculty.id,
        )
    )

    # 4. CampusOne Fees & Sample Certificate Request
    db.session.add_all(
        [
            FeeRecord(
                user_id=student.id,
                description="Semester 5 Tuition Fee (Demo)",
                amount=12500,
                due_date=today - timedelta(days=10),
                status="Paid",
                receipt_ref="REC-2026-8841",
            ),
            FeeRecord(
                user_id=student.id,
                description="University Exam Registration Fee (Demo)",
                amount=1200,
                due_date=today + timedelta(days=4),
                status="Pending",
                receipt_ref=None,
            ),
            FeeRecord(
                user_id=student.id,
                description="Central Library Caution Deposit Balance (Demo)",
                amount=350,
                due_date=today - timedelta(days=2),
                status="Overdue",
                receipt_ref=None,
            ),
        ]
    )

    db.session.add(
        CertificateRequest(
            user_id=student.id,
            cert_type="Fee",
            purpose="Bank education loan renewal (Demo record)",
            application_id="CR-2026-0001",
            status="Processing",
            remarks="Verified against demo accounts ledger; awaiting final seal.",
            handled_by=admin.id,
        )
    )

    # 5. InternTrust Student Profile & Seeded Internships
    db.session.add(
        StudentProfile(
            user_id=student.id,
            skills="html, css",
            interests="Frontend Web Development, UI Accessibility",
            resume_link="https://example.edu/demo-portfolio/ananya",
        )
    )

    flags_clean = check_scam_risk(
        company="TechNova Labs (Demo)",
        title="Web Development Intern",
        description="Build responsive frontend components and work with mentors on accessibility.",
        stipend="₹8,000 / month",
        contact_email="careers@technova-demo.example",
        company_website="https://technova-demo.example",
    )
    intern_approved = Internship(
        recruiter_id=recruiter.id,
        company="TechNova Labs (Demo)",
        title="Web Development Intern",
        description=(
            "Fictional Demo Internship: Collaborate with our web engineering team to build "
            "accessible UI views using HTML, CSS, and JavaScript."
        ),
        required_skills="html, css, javascript",
        eligible_branches="CSE, IT, ECE",
        stipend="₹8,000 / month",
        duration="2 Months",
        location="Kochi / Hybrid",
        deadline=today + timedelta(days=12),
        status="Approved",
        reviewer_id=placement.id,
        review_note="Company details, stipend, and eligibility checked.",
        company_website="https://technova-demo.example",
        contact_email="careers@technova-demo.example",
        checklist_json=json.dumps(
            {
                "company_details": True,
                "no_upfront_fee": True,
                "clear_stipend_eligibility": True,
            }
        ),
        scam_flags_json=json.dumps(flags_clean),
    )

    flags_pending = check_scam_risk(
        company="CloudPulse Systems (Demo)",
        title="Python & SQL Backend Intern",
        description="Assist with Flask REST APIs, database queries, and automated tests.",
        stipend="₹10,000 / month",
        contact_email="talent@cloudpulse-demo.example",
        company_website="https://cloudpulse-demo.example",
    )
    intern_pending = Internship(
        recruiter_id=recruiter.id,
        company="CloudPulse Systems (Demo)",
        title="Python & SQL Backend Intern",
        description=(
            "Fictional Demo Internship: Work on Python Flask services, SQLite/PostgreSQL "
            "schemas, and pytest integration tests."
        ),
        required_skills="python, flask, sql",
        eligible_branches="CSE, IT",
        stipend="₹10,000 / month",
        duration="3 Months",
        location="Thiruvananthapuram",
        deadline=today + timedelta(days=15),
        status="Pending",
        company_website="https://cloudpulse-demo.example",
        contact_email="talent@cloudpulse-demo.example",
        scam_flags_json=json.dumps(flags_pending),
    )
    db.session.add_all([intern_approved, intern_pending])

    # Welcome Notification
    db.session.add(
        Notification(
            user_id=student.id,
            message="Urgent CSE Sem 5 notice posted: End-Semester Exam Registration.",
            link="/hub",
            is_read=False,
        )
    )

    db.session.commit()
