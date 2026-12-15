from datetime import datetime, timedelta
from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import or_

from decorators import role_required
from extensions import db
from models import Notice, NoticeHistory, Notification, User, UserTask
from utils import build_notice_ics, compute_deadline_info, utcnow


hub_bp = Blueprint("hub", __name__)

CATEGORIES = ["Exam", "Scholarship", "Event", "Fee", "General"]
PRIORITIES = ["Normal", "Urgent"]
DEPARTMENTS = ["CSE", "ECE", "EEE", "ME", "CE", "IT"]


def _base_notice_query_for_user(user):
    query = Notice.query.filter_by(is_active=True)
    if user.role == "student":
        query = query.filter(
            or_(Notice.department.is_(None), Notice.department == user.department),
            or_(Notice.semester.is_(None), Notice.semester == user.semester),
        )
    return query


def _parse_deadline(raw: str):
    raw = (raw or "").strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    return None


def _notify_affected_students(notice: Notice, msg: str):
    q = User.query.filter_by(role="student", is_active=True)
    if notice.department:
        q = q.filter_by(department=notice.department)
    if notice.semester:
        q = q.filter_by(semester=notice.semester)
    students = q.all()
    link = url_for("hub.detail", notice_id=notice.id)
    for stu in students:
        db.session.add(Notification(user_id=stu.id, message=msg, link=link))


@hub_bp.route("/")
@login_required
def index():
    category = (request.args.get("category") or "").strip()
    q_text = (request.args.get("q") or "").strip()
    urgent_only = request.args.get("urgent") == "1"

    query = _base_notice_query_for_user(current_user)
    if category in CATEGORIES:
        query = query.filter_by(category=category)
    if urgent_only:
        query = query.filter_by(priority="Urgent")
    if q_text:
        pattern = f"%{q_text}%"
        query = query.filter(or_(Notice.title.ilike(pattern), Notice.body.ilike(pattern)))

    notices = query.order_by(
        Notice.priority.desc(),
        Notice.deadline.asc().nullslast(),
        Notice.created_at.desc(),
    ).all()

    tasks_by_notice = {
        t.notice_id: t for t in UserTask.query.filter_by(user_id=current_user.id).all()
    }
    now = utcnow()
    items = [
        {
            "notice": n,
            "countdown": compute_deadline_info(n.deadline, now),
            "task": tasks_by_notice.get(n.id),
        }
        for n in notices
    ]

    return render_template(
        "hub/index.html",
        items=items,
        categories=CATEGORIES,
        selected_category=category,
        q_text=q_text,
        urgent_only=urgent_only,
    )


@hub_bp.route("/digest")
@login_required
def digest():
    now = utcnow()
    week_end = now + timedelta(days=7)
    notices = (
        _base_notice_query_for_user(current_user)
        .filter(Notice.deadline.isnot(None), Notice.deadline <= week_end)
        .order_by(Notice.deadline.asc())
        .all()
    )
    tasks_by_notice = {
        t.notice_id: t for t in UserTask.query.filter_by(user_id=current_user.id).all()
    }
    items = [
        {
            "notice": n,
            "countdown": compute_deadline_info(n.deadline, now),
            "task": tasks_by_notice.get(n.id),
        }
        for n in notices
    ]
    return render_template("hub/digest.html", items=items)


@hub_bp.route("/notice/<int:notice_id>")
@login_required
def detail(notice_id):
    notice = db.session.get(Notice, notice_id)
    if not notice or not notice.is_active:
        abort(404)
    if current_user.role == "student":
        if notice.department and notice.department != current_user.department:
            abort(403)
        if notice.semester and notice.semester != current_user.semester:
            abort(403)

    task = UserTask.query.filter_by(user_id=current_user.id, notice_id=notice.id).first()
    countdown = compute_deadline_info(notice.deadline)
    return render_template("hub/detail.html", notice=notice, task=task, countdown=countdown)


@hub_bp.route("/new", methods=["GET", "POST"])
@role_required("faculty", "admin")
def create_notice():
    if request.method == "POST":
        title = (request.form.get("title") or "").strip()
        body = (request.form.get("body") or "").strip()
        category = (request.form.get("category") or "General").strip()
        department = (request.form.get("department") or "").strip() or None
        semester_raw = (request.form.get("semester") or "").strip()
        deadline = _parse_deadline(request.form.get("deadline") or "")
        source_url = (request.form.get("source_url") or "").strip() or None
        priority = (request.form.get("priority") or "Normal").strip()

        if not title or not body or category not in CATEGORIES or priority not in PRIORITIES:
            flash("Provide a valid title, body, category, and priority.", "danger")
            return render_template(
                "hub/form.html",
                notice=None,
                categories=CATEGORIES,
                priorities=PRIORITIES,
                departments=DEPARTMENTS,
            ), 400

        semester = int(semester_raw) if semester_raw.isdigit() else None
        notice = Notice(
            title=title,
            body=body,
            category=category,
            department=department,
            semester=semester,
            deadline=deadline,
            source_url=source_url,
            priority=priority,
            author_id=current_user.id,
            is_active=True,
        )
        db.session.add(notice)
        db.session.flush()
        db.session.add(
            NoticeHistory(
                notice_id=notice.id,
                change_summary="Initial notice published.",
                changed_by=current_user.id,
            )
        )
        _notify_affected_students(
            notice, f"New {notice.category} notice ({notice.priority}): {notice.title}"
        )
        db.session.commit()
        flash("Notice published and matching students notified.", "success")
        return redirect(url_for("hub.detail", notice_id=notice.id))

    return render_template(
        "hub/form.html",
        notice=None,
        categories=CATEGORIES,
        priorities=PRIORITIES,
        departments=DEPARTMENTS,
    )


@hub_bp.route("/notice/<int:notice_id>/edit", methods=["GET", "POST"])
@role_required("faculty", "admin")
def edit_notice(notice_id):
    notice = db.session.get(Notice, notice_id)
    if not notice:
        abort(404)

    if request.method == "POST":
        old_deadline = notice.deadline
        old_title = notice.title

        title = (request.form.get("title") or "").strip()
        body = (request.form.get("body") or "").strip()
        category = (request.form.get("category") or "General").strip()
        department = (request.form.get("department") or "").strip() or None
        semester_raw = (request.form.get("semester") or "").strip()
        new_deadline = _parse_deadline(request.form.get("deadline") or "")
        source_url = (request.form.get("source_url") or "").strip() or None
        priority = (request.form.get("priority") or "Normal").strip()
        summary = (request.form.get("change_summary") or "").strip()

        if not title or not body or category not in CATEGORIES or priority not in PRIORITIES:
            flash("Invalid notice fields.", "danger")
            return render_template(
                "hub/form.html",
                notice=notice,
                categories=CATEGORIES,
                priorities=PRIORITIES,
                departments=DEPARTMENTS,
            ), 400

        notice.title = title
        notice.body = body
        notice.category = category
        notice.department = department
        notice.semester = int(semester_raw) if semester_raw.isdigit() else None
        notice.deadline = new_deadline
        notice.source_url = source_url
        notice.priority = priority
        notice.updated_at = utcnow()

        deadline_changed = old_deadline != new_deadline
        if not summary:
            summary = "Deadline changed" if deadline_changed else "Notice details updated"
            if old_title != title:
                summary += f" (Title: {title})"

        db.session.add(
            NoticeHistory(
                notice_id=notice.id,
                change_summary=summary,
                changed_by=current_user.id,
            )
        )
        alert_prefix = "Deadline changed" if deadline_changed else "Notice updated"
        _notify_affected_students(notice, f"{alert_prefix}: {notice.title}")
        db.session.commit()
        flash("Notice updated and change history recorded.", "success")
        return redirect(url_for("hub.detail", notice_id=notice.id))

    return render_template(
        "hub/form.html",
        notice=notice,
        categories=CATEGORIES,
        priorities=PRIORITIES,
        departments=DEPARTMENTS,
    )


@hub_bp.route("/notice/<int:notice_id>/task", methods=["POST"])
@login_required
def toggle_task(notice_id):
    notice = db.session.get(Notice, notice_id)
    if not notice or not notice.is_active:
        abort(404)
    action = (request.form.get("action") or "complete").strip()
    task = UserTask.query.filter_by(user_id=current_user.id, notice_id=notice.id).first()

    if action == "save":
        if not task:
            task = UserTask(user_id=current_user.id, notice_id=notice.id, is_completed=False)
            db.session.add(task)
            flash("Added notice to your tasks.", "success")
    elif action == "reopen":
        if task:
            task.is_completed = False
            task.completed_at = None
            flash("Task marked pending again.", "info")
    else:  # complete
        if not task:
            task = UserTask(
                user_id=current_user.id,
                notice_id=notice.id,
                is_completed=True,
                completed_at=utcnow(),
            )
            db.session.add(task)
        else:
            task.is_completed = True
            task.completed_at = utcnow()
        flash("Marked notice task as completed!", "success")

    db.session.commit()
    return redirect(request.referrer or url_for("hub.detail", notice_id=notice.id))


@hub_bp.route("/notice/<int:notice_id>/calendar.ics")
@login_required
def download_ics(notice_id):
    notice = db.session.get(Notice, notice_id)
    if not notice or not notice.is_active:
        abort(404)
    if current_user.role == "student":
        if notice.department and notice.department != current_user.department:
            abort(403)
        if notice.semester and notice.semester != current_user.semester:
            abort(403)

    detail_url = url_for("hub.detail", notice_id=notice.id, _external=True)
    ics_body = build_notice_ics(notice, detail_url=detail_url)
    return Response(
        ics_body,
        mimetype="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="notice-{notice.id}.ics"'
        },
    )
