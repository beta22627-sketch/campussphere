from datetime import date, timedelta
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import or_

from decorators import role_required
from extensions import db
from models import (
    Application,
    CertificateRequest,
    DigitalID,
    FeeRecord,
    Internship,
    ListingReport,
    MenuItem,
    Notice,
    Notification,
    Order,
    PickupSlot,
    StudentProfile,
    User,
    UserTask,
)
from utils import compute_deadline_info, compute_skill_match, utcnow


main_bp = Blueprint("main", __name__)

ALL_ROLES = [
    "student",
    "faculty",
    "admin",
    "canteen_staff",
    "accounts_staff",
    "placement_officer",
    "recruiter",
]


@main_bp.route("/")
def landing():
    return render_template("landing.html")


@main_bp.route("/about")
def about():
    return render_template("about.html")


@main_bp.route("/dashboard")
@login_required
def dashboard():
    now = utcnow()
    today = date.today()
    role = current_user.role
    context = {"now": now}

    if role == "student":
        # Today's latest active canteen order/token
        latest_order = (
            Order.query.filter_by(user_id=current_user.id)
            .order_by(Order.created_at.desc())
            .first()
        )
        # Upcoming notices matching dept/sem
        notices_q = (
            Notice.query.filter(
                Notice.is_active.is_(True),
                or_(Notice.department.is_(None), Notice.department == current_user.department),
                or_(Notice.semester.is_(None), Notice.semester == current_user.semester),
            )
            .order_by(Notice.deadline.asc().nullslast(), Notice.created_at.desc())
            .limit(5)
            .all()
        )
        completed_ids = {
            t.notice_id
            for t in UserTask.query.filter_by(user_id=current_user.id, is_completed=True).all()
        }
        upcoming_notices = [
            {
                "notice": n,
                "countdown": compute_deadline_info(n.deadline, now),
                "completed": n.id in completed_ids,
            }
            for n in notices_q
        ]
        # Certificates & Fees
        recent_certs = (
            CertificateRequest.query.filter_by(user_id=current_user.id)
            .order_by(CertificateRequest.updated_at.desc())
            .limit(4)
            .all()
        )
        pending_fees = FeeRecord.query.filter(
            FeeRecord.user_id == current_user.id,
            FeeRecord.status.in_(["Pending", "Overdue"]),
        ).all()
        # Top matched internships
        profile = StudentProfile.query.filter_by(user_id=current_user.id).first()
        skills_str = profile.skills if profile else ""
        approved_internships = (
            Internship.query.filter_by(status="Approved")
            .order_by(Internship.created_at.desc())
            .all()
        )
        matched_internships = []
        for item in approved_internships:
            m = compute_skill_match(skills_str, item.required_skills)
            matched_internships.append({"internship": item, "match": m})
        matched_internships.sort(
            key=lambda x: (x["match"]["score"] is not None, x["match"]["score"] or -1),
            reverse=True,
        )

        context.update(
            {
                "latest_order": latest_order,
                "upcoming_notices": upcoming_notices,
                "recent_certs": recent_certs,
                "pending_fees": pending_fees,
                "top_internships": matched_internships[:3],
            }
        )

    elif role == "canteen_staff":
        active_orders = (
            Order.query.filter(Order.status.in_(["Pending", "Preparing", "Ready"]))
            .order_by(Order.created_at.asc())
            .all()
        )
        slots_today = PickupSlot.query.filter_by(date=today).order_by(PickupSlot.start_time.asc()).all()
        context.update(
            {
                "pending_count": sum(1 for o in active_orders if o.status == "Pending"),
                "preparing_count": sum(1 for o in active_orders if o.status == "Preparing"),
                "ready_count": sum(1 for o in active_orders if o.status == "Ready"),
                "slots_today": slots_today,
                "active_orders": active_orders[:8],
            }
        )

    elif role == "faculty":
        recent_notices = (
            Notice.query.filter_by(author_id=current_user.id)
            .order_by(Notice.updated_at.desc())
            .limit(6)
            .all()
        )
        context.update(
            {
                "recent_notices": recent_notices,
                "total_active_notices": Notice.query.filter_by(is_active=True).count(),
            }
        )

    elif role == "accounts_staff":
        overdue_fees = FeeRecord.query.filter_by(status="Overdue").all()
        pending_fees = FeeRecord.query.filter_by(status="Pending").all()
        context.update(
            {
                "overdue_fees": overdue_fees[:8],
                "overdue_count": len(overdue_fees),
                "pending_count": len(pending_fees),
            }
        )

    elif role == "placement_officer":
        pending_listings = (
            Internship.query.filter_by(status="Pending")
            .order_by(Internship.created_at.desc())
            .all()
        )
        open_reports = ListingReport.query.filter_by(status="Open").count()
        context.update(
            {
                "pending_listings": pending_listings,
                "approved_count": Internship.query.filter_by(status="Approved").count(),
                "open_reports": open_reports,
            }
        )

    elif role == "recruiter":
        my_listings = (
            Internship.query.filter_by(recruiter_id=current_user.id)
            .order_by(Internship.created_at.desc())
            .all()
        )
        listing_ids = [i.id for i in my_listings]
        total_applicants = (
            Application.query.filter(Application.internship_id.in_(listing_ids)).count()
            if listing_ids
            else 0
        )
        context.update(
            {
                "my_listings": my_listings,
                "total_applicants": total_applicants,
            }
        )

    elif role == "admin":
        context.update(
            {
                "bite_orders_count": Order.query.count(),
                "bite_active_orders": Order.query.filter(
                    Order.status.in_(["Pending", "Preparing", "Ready"])
                ).count(),
                "hub_notices_count": Notice.query.filter_by(is_active=True).count(),
                "one_certs_total": CertificateRequest.query.count(),
                "one_certs_pending": CertificateRequest.query.filter(
                    CertificateRequest.status.in_(["Submitted", "Processing"])
                ).count(),
                "one_fees_overdue": FeeRecord.query.filter_by(status="Overdue").count(),
                "intern_total": Internship.query.count(),
                "intern_pending": Internship.query.filter_by(status="Pending").count(),
                "intern_reports_open": ListingReport.query.filter_by(status="Open").count(),
                "users_count": User.query.count(),
            }
        )

    return render_template("dashboard.html", **context)


@main_bp.route("/search")
@login_required
def global_search():
    q = (request.args.get("q") or "").strip()
    notices = []
    internships = []
    menu_items = []
    if q:
        pattern = f"%{q}%"
        notices_q = Notice.query.filter(
            Notice.is_active.is_(True),
            or_(Notice.title.ilike(pattern), Notice.body.ilike(pattern)),
        )
        if current_user.role == "student":
            notices_q = notices_q.filter(
                or_(Notice.department.is_(None), Notice.department == current_user.department),
                or_(Notice.semester.is_(None), Notice.semester == current_user.semester),
            )
        notices = notices_q.order_by(Notice.created_at.desc()).limit(20).all()

        internships = (
            Internship.query.filter(
                Internship.status == "Approved",
                or_(
                    Internship.title.ilike(pattern),
                    Internship.company.ilike(pattern),
                    Internship.required_skills.ilike(pattern),
                ),
            )
            .order_by(Internship.created_at.desc())
            .limit(20)
            .all()
        )
        menu_items = (
            MenuItem.query.filter(
                or_(MenuItem.name.ilike(pattern), MenuItem.category.ilike(pattern))
            )
            .order_by(MenuItem.name.asc())
            .limit(20)
            .all()
        )

    return render_template(
        "search.html",
        q=q,
        notices=notices,
        internships=internships,
        menu_items=menu_items,
    )


@main_bp.route("/notifications/<int:notif_id>/read", methods=["POST"])
@login_required
def mark_notification_read(notif_id):
    notif = db.session.get(Notification, notif_id)
    if not notif or notif.user_id != current_user.id:
        flash("Notification not found.", "warning")
        return redirect(url_for("main.dashboard"))
    notif.is_read = True
    db.session.commit()
    if notif.link:
        return redirect(notif.link)
    return redirect(request.referrer or url_for("main.dashboard"))


@main_bp.route("/notifications/read-all", methods=["POST"])
@login_required
def mark_all_notifications_read():
    Notification.query.filter_by(user_id=current_user.id, is_read=False).update(
        {"is_read": True}
    )
    db.session.commit()
    flash("All notifications marked as read.", "info")
    return redirect(request.referrer or url_for("main.dashboard"))


@main_bp.route("/admin/users")
@role_required("admin")
def admin_users():
    users = User.query.order_by(User.created_at.desc()).all()
    return render_template("admin_users.html", users=users, roles=ALL_ROLES)


@main_bp.route("/admin/users/create", methods=["POST"])
@role_required("admin")
def admin_create_user():
    name = (request.form.get("name") or "").strip()
    email = (request.form.get("email") or "").strip().lower()
    password = request.form.get("password") or ""
    role = (request.form.get("role") or "").strip()
    department = (request.form.get("department") or "").strip() or None
    semester_raw = (request.form.get("semester") or "").strip()
    student_id = (request.form.get("student_id") or "").strip().upper() or None

    if not name or not email or len(password) < 6 or role not in ALL_ROLES:
        flash("Provide valid name, email, role, and password (min 6 chars).", "danger")
        return redirect(url_for("main.admin_users"))

    if User.query.filter_by(email=email).first():
        flash("Email already exists.", "warning")
        return redirect(url_for("main.admin_users"))

    if student_id and User.query.filter_by(student_id=student_id).first():
        flash("Student ID already exists.", "warning")
        return redirect(url_for("main.admin_users"))

    semester = int(semester_raw) if semester_raw.isdigit() else None
    u = User(
        name=name,
        email=email,
        role=role,
        department=department,
        semester=semester,
        student_id=student_id,
        is_active=True,
    )
    u.set_password(password)
    db.session.add(u)
    db.session.flush()

    if role == "student":
        db.session.add(DigitalID(user_id=u.id, is_active=True))
        db.session.add(StudentProfile(user_id=u.id, skills=""))

    db.session.commit()
    flash(f"Created user {u.email} ({u.role}).", "success")
    return redirect(url_for("main.admin_users"))


@main_bp.route("/admin/users/<int:user_id>/toggle", methods=["POST"])
@role_required("admin")
def admin_toggle_user(user_id):
    user = db.session.get(User, user_id)
    if not user:
        flash("User not found.", "warning")
        return redirect(url_for("main.admin_users"))
    if user.id == current_user.id:
        flash("You cannot deactivate your own admin account.", "warning")
        return redirect(url_for("main.admin_users"))
    user.is_active = not user.is_active
    db.session.commit()
    flash(f"Updated status for {user.email}.", "success")
    return redirect(url_for("main.admin_users"))


@main_bp.route("/admin/users/<int:user_id>/role", methods=["POST"])
@role_required("admin")
def admin_change_role(user_id):
    user = db.session.get(User, user_id)
    new_role = (request.form.get("role") or "").strip()
    if not user or new_role not in ALL_ROLES:
        flash("Invalid user or role.", "danger")
        return redirect(url_for("main.admin_users"))
    if user.id == current_user.id and new_role != "admin":
        flash("You cannot remove your own admin role.", "warning")
        return redirect(url_for("main.admin_users"))
    user.role = new_role
    if new_role == "student":
        if not user.digital_id:
            db.session.add(DigitalID(user_id=user.id, is_active=True))
        if not user.student_profile:
            db.session.add(StudentProfile(user_id=user.id, skills=""))
    db.session.commit()
    flash(f"Updated role for {user.email} to {new_role}.", "success")
    return redirect(url_for("main.admin_users"))
