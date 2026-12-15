from datetime import datetime
import json
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import or_

from decorators import role_required
from extensions import db
from models import (
    Application,
    Internship,
    ListingReport,
    Notification,
    StudentProfile,
    User,
)
from utils import check_scam_risk, compute_skill_match, normalize_skills_str


intern_bp = Blueprint("intern", __name__)

APP_STATUSES = ["Applied", "Shortlisted", "Rejected", "Selected"]


def _parse_flags(item: Internship) -> list[str]:
    if not item.scam_flags_json:
        return []
    try:
        return json.loads(item.scam_flags_json)
    except ValueError:
        return []


def _parse_checklist(item: Internship) -> dict:
    if not item.checklist_json:
        return {}
    try:
        return json.loads(item.checklist_json)
    except ValueError:
        return {}


@intern_bp.route("/")
@role_required("student", "recruiter", "placement_officer", "admin")
def index():
    if current_user.role == "recruiter":
        my_listings = (
            Internship.query.filter_by(recruiter_id=current_user.id)
            .order_by(Internship.created_at.desc())
            .all()
        )
        return render_template("intern/recruiter_index.html", listings=my_listings)

    if current_user.role == "placement_officer":
        return redirect(url_for("intern.officer_dashboard"))

    # Student (and Admin browsing approved feed)
    branch_q = (request.args.get("branch") or "").strip()
    stipend_q = (request.args.get("stipend") or "").strip()
    duration_q = (request.args.get("duration") or "").strip()
    skill_q = (request.args.get("skill") or "").strip().lower()
    search_q = (request.args.get("q") or "").strip()

    query = Internship.query.filter_by(status="Approved")
    if branch_q:
        query = query.filter(
            or_(
                Internship.eligible_branches.ilike(f"%{branch_q}%"),
                Internship.eligible_branches.ilike("%All%"),
            )
        )
    if stipend_q:
        query = query.filter(Internship.stipend.ilike(f"%{stipend_q}%"))
    if duration_q:
        query = query.filter(Internship.duration.ilike(f"%{duration_q}%"))
    if skill_q:
        query = query.filter(Internship.required_skills.ilike(f"%{skill_q}%"))
    if search_q:
        pat = f"%{search_q}%"
        query = query.filter(
            or_(
                Internship.title.ilike(pat),
                Internship.company.ilike(pat),
                Internship.description.ilike(pat),
            )
        )

    listings = query.order_by(Internship.created_at.desc()).all()
    profile = StudentProfile.query.filter_by(user_id=current_user.id).first()
    skills_str = profile.skills if profile else ""

    applied_ids = {
        a.internship_id
        for a in Application.query.filter_by(user_id=current_user.id).all()
    }

    cards = []
    for item in listings:
        match = compute_skill_match(skills_str, item.required_skills)
        cards.append(
            {
                "internship": item,
                "match": match,
                "applied": item.id in applied_ids,
            }
        )

    cards.sort(
        key=lambda c: (c["match"]["score"] is not None, c["match"]["score"] or -1),
        reverse=True,
    )

    return render_template(
        "intern/index.html",
        cards=cards,
        profile=profile,
        filters={
            "branch": branch_q,
            "stipend": stipend_q,
            "duration": duration_q,
            "skill": skill_q,
            "q": search_q,
        },
    )


@intern_bp.route("/profile", methods=["GET", "POST"])
@role_required("student")
def profile():
    prof = StudentProfile.query.filter_by(user_id=current_user.id).first()
    if not prof:
        prof = StudentProfile(user_id=current_user.id, skills="")
        db.session.add(prof)
        db.session.commit()

    if request.method == "POST":
        prof.skills = normalize_skills_str(request.form.get("skills") or "")
        prof.interests = (request.form.get("interests") or "").strip() or None
        prof.resume_link = (request.form.get("resume_link") or "").strip() or None
        db.session.commit()
        flash("Skill profile updated.", "success")
        return redirect(url_for("intern.profile"))

    return render_template("intern/profile.html", profile=prof)


@intern_bp.route("/new", methods=["GET", "POST"])
@role_required("recruiter", "admin")
def new_listing():
    if request.method == "POST":
        company = (request.form.get("company") or "").strip()
        title = (request.form.get("title") or "").strip()
        description = (request.form.get("description") or "").strip()
        required_skills = normalize_skills_str(request.form.get("required_skills") or "")
        eligible_branches = (request.form.get("eligible_branches") or "All").strip()
        stipend = (request.form.get("stipend") or "").strip()
        duration = (request.form.get("duration") or "").strip()
        location = (request.form.get("location") or "").strip()
        company_website = (request.form.get("company_website") or "").strip() or None
        contact_email = (request.form.get("contact_email") or "").strip() or None
        deadline_raw = (request.form.get("deadline") or "").strip()

        if not company or not title or not description or not required_skills or not stipend or not duration or not location:
            flash("Please complete all required listing fields.", "danger")
            return render_template("intern/form.html"), 400

        deadline = None
        if deadline_raw:
            try:
                deadline = datetime.strptime(deadline_raw, "%Y-%m-%d").date()
            except ValueError:
                flash("Invalid deadline date.", "danger")
                return render_template("intern/form.html"), 400

        flags = check_scam_risk(
            company=company,
            title=title,
            description=description,
            stipend=stipend,
            contact_email=contact_email or "",
            company_website=company_website or "",
        )

        listing = Internship(
            recruiter_id=current_user.id,
            company=company,
            title=title,
            description=description,
            required_skills=required_skills,
            eligible_branches=eligible_branches,
            stipend=stipend,
            duration=duration,
            location=location,
            deadline=deadline,
            status="Pending",
            company_website=company_website,
            contact_email=contact_email,
            scam_flags_json=json.dumps(flags),
        )
        db.session.add(listing)
        db.session.flush()

        officers = User.query.filter(User.role.in_(["placement_officer", "admin"]), User.is_active.is_(True)).all()
        for off in officers:
            db.session.add(
                Notification(
                    user_id=off.id,
                    message=f"New internship submitted for review: {title} at {company}.",
                    link=url_for("intern.officer_dashboard"),
                )
            )
        db.session.commit()
        flash("Internship submitted for placement officer review.", "success")
        return redirect(url_for("intern.index"))

    return render_template("intern/form.html")


@intern_bp.route("/<int:internship_id>")
@role_required("student", "recruiter", "placement_officer", "admin")
def detail(internship_id):
    item = db.session.get(Internship, internship_id)
    if not item:
        abort(404)

    if current_user.role == "student" and item.status != "Approved":
        abort(403)
    if current_user.role == "recruiter" and item.recruiter_id != current_user.id and item.status != "Approved":
        abort(403)

    match = None
    existing_app = None
    if current_user.role == "student":
        prof = StudentProfile.query.filter_by(user_id=current_user.id).first()
        match = compute_skill_match(prof.skills if prof else "", item.required_skills)
        existing_app = Application.query.filter_by(
            user_id=current_user.id, internship_id=item.id
        ).first()

    return render_template(
        "intern/detail.html",
        internship=item,
        match=match,
        existing_app=existing_app,
        scam_flags=_parse_flags(item),
        checklist=_parse_checklist(item),
    )


@intern_bp.route("/<int:internship_id>/apply", methods=["POST"])
@role_required("student")
def apply(internship_id):
    item = db.session.get(Internship, internship_id)
    if not item or item.status != "Approved":
        abort(404)

    existing = Application.query.filter_by(
        user_id=current_user.id, internship_id=item.id
    ).first()
    if existing:
        flash("You have already applied to this internship.", "info")
        return redirect(url_for("intern.detail", internship_id=item.id))

    app_rec = Application(user_id=current_user.id, internship_id=item.id, status="Applied")
    db.session.add(app_rec)
    db.session.add(
        Notification(
            user_id=item.recruiter_id,
            message=f"{current_user.name} applied to '{item.title}'.",
            link=url_for("intern.applicants", internship_id=item.id),
        )
    )
    db.session.commit()
    flash("Application submitted!", "success")
    return redirect(url_for("intern.my_applications"))


@intern_bp.route("/my-applications")
@role_required("student")
def my_applications():
    apps = (
        Application.query.filter_by(user_id=current_user.id)
        .order_by(Application.applied_at.desc())
        .all()
    )
    return render_template("intern/my_applications.html", applications=apps)


@intern_bp.route("/<int:internship_id>/report", methods=["POST"])
@role_required("student")
def report_listing(internship_id):
    item = db.session.get(Internship, internship_id)
    if not item:
        abort(404)
    reason = (request.form.get("reason") or "").strip()
    if len(reason) < 5:
        flash("Please describe why this listing looks suspicious (min 5 characters).", "warning")
        return redirect(url_for("intern.detail", internship_id=item.id))

    db.session.add(
        ListingReport(
            internship_id=item.id,
            reported_by=current_user.id,
            reason=reason,
            status="Open",
        )
    )
    officers = User.query.filter(User.role.in_(["placement_officer", "admin"]), User.is_active.is_(True)).all()
    for off in officers:
        db.session.add(
            Notification(
                user_id=off.id,
                message=f"Suspicious listing reported: {item.title} ({item.company}).",
                link=url_for("intern.officer_dashboard"),
            )
        )
    db.session.commit()
    flash("Thank you. Your report has been sent to the Placement Officer.", "info")
    return redirect(url_for("intern.detail", internship_id=item.id))


@intern_bp.route("/<int:internship_id>/applicants")
@role_required("recruiter", "placement_officer", "admin")
def applicants(internship_id):
    item = db.session.get(Internship, internship_id)
    if not item:
        abort(404)
    if current_user.role == "recruiter" and item.recruiter_id != current_user.id:
        abort(403)

    apps = (
        Application.query.filter_by(internship_id=item.id)
        .order_by(Application.applied_at.desc())
        .all()
    )
    enriched = []
    for a in apps:
        prof = StudentProfile.query.filter_by(user_id=a.user_id).first()
        m = compute_skill_match(prof.skills if prof else "", item.required_skills)
        enriched.append({"application": a, "profile": prof, "match": m})
    return render_template(
        "intern/applicants.html",
        internship=item,
        entries=enriched,
        statuses=APP_STATUSES,
    )


@intern_bp.route("/applications/<int:app_id>/status", methods=["POST"])
@role_required("recruiter", "placement_officer", "admin")
def update_application_status(app_id):
    app_rec = db.session.get(Application, app_id)
    if not app_rec:
        abort(404)
    if current_user.role == "recruiter" and app_rec.internship.recruiter_id != current_user.id:
        abort(403)

    new_status = (request.form.get("status") or "").strip()
    if new_status not in APP_STATUSES:
        flash("Invalid application status.", "danger")
        return redirect(url_for("intern.applicants", internship_id=app_rec.internship_id))

    app_rec.status = new_status
    db.session.add(
        Notification(
            user_id=app_rec.user_id,
            message=f"Your application for '{app_rec.internship.title}' is now {new_status}.",
            link=url_for("intern.my_applications"),
        )
    )
    db.session.commit()
    flash(f"Updated applicant status to {new_status}.", "success")
    return redirect(url_for("intern.applicants", internship_id=app_rec.internship_id))


@intern_bp.route("/officer")
@role_required("placement_officer", "admin")
def officer_dashboard():
    pending = [
        {"item": i, "flags": _parse_flags(i)}
        for i in Internship.query.filter_by(status="Pending")
        .order_by(Internship.created_at.desc())
        .all()
    ]
    all_listings = Internship.query.order_by(Internship.created_at.desc()).all()
    reports = ListingReport.query.order_by(ListingReport.created_at.desc()).all()
    return render_template(
        "intern/officer.html",
        pending=pending,
        all_listings=all_listings,
        reports=reports,
    )


@intern_bp.route("/officer/<int:internship_id>/review", methods=["POST"])
@role_required("placement_officer", "admin")
def officer_review(internship_id):
    item = db.session.get(Internship, internship_id)
    if not item:
        abort(404)

    decision = (request.form.get("decision") or "").strip()
    review_note = (request.form.get("review_note") or "").strip()
    chk_company = request.form.get("chk_company") == "1"
    chk_no_fee = request.form.get("chk_no_fee") == "1"
    chk_stipend = request.form.get("chk_stipend") == "1"

    if decision not in ("Approved", "Rejected"):
        flash("Invalid review decision.", "danger")
        return redirect(url_for("intern.officer_dashboard"))

    if decision == "Approved" and not (chk_company and chk_no_fee and chk_stipend):
        flash("Confirm all 3 verification checklist boxes before approving.", "warning")
        return redirect(url_for("intern.officer_dashboard"))

    if decision == "Rejected" and not review_note:
        flash("Provide a review note when rejecting a listing.", "warning")
        return redirect(url_for("intern.officer_dashboard"))

    item.status = decision
    item.reviewer_id = current_user.id
    item.review_note = review_note or "Reviewed and approved."
    item.checklist_json = json.dumps(
        {
            "company_details": chk_company,
            "no_upfront_fee": chk_no_fee,
            "clear_stipend_eligibility": chk_stipend,
        }
    )

    db.session.add(
        Notification(
            user_id=item.recruiter_id,
            message=f"Your internship '{item.title}' was {decision} by the Placement Officer.",
            link=url_for("intern.index"),
        )
    )
    db.session.commit()
    flash(f"Listing '{item.title}' marked {decision}.", "success")
    return redirect(url_for("intern.officer_dashboard"))


@intern_bp.route("/officer/reports/<int:report_id>/resolve", methods=["POST"])
@role_required("placement_officer", "admin")
def resolve_report(report_id):
    rep = db.session.get(ListingReport, report_id)
    if not rep:
        abort(404)
    action = (request.form.get("action") or "dismiss").strip()
    rep.status = "Reviewed"
    if action == "suspend":
        rep.internship.status = "Rejected"
        rep.internship.reviewer_id = current_user.id
        rep.internship.review_note = f"Suspended following report: {rep.reason}"
        db.session.add(
            Notification(
                user_id=rep.internship.recruiter_id,
                message=f"Listing '{rep.internship.title}' was suspended after review.",
                link=url_for("intern.index"),
            )
        )
        flash("Listing suspended and report marked Reviewed.", "warning")
    else:
        flash("Report marked Reviewed.", "info")
    db.session.commit()
    return redirect(url_for("intern.officer_dashboard"))
