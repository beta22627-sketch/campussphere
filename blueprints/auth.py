from urllib.parse import urlparse
from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from extensions import db
from models import DigitalID, StudentProfile, User


auth_bp = Blueprint("auth", __name__)

ALLOWED_SELF_ROLES = {"student", "recruiter"}
DEPARTMENTS = ["CSE", "ECE", "EEE", "ME", "CE", "IT"]


def _is_safe_next_url(target: str) -> bool:
    if not target:
        return False
    parsed = urlparse(target)
    return parsed.scheme == "" and parsed.netloc == "" and target.startswith("/")


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        user = User.query.filter_by(email=email).first()

        if not user or not user.check_password(password):
            flash("Invalid email or password.", "danger")
            return render_template("auth/login.html", email=email), 401

        if not user.is_active:
            flash("Your account is deactivated. Please contact the administrator.", "danger")
            return render_template("auth/login.html", email=email), 403

        login_user(user)
        flash(f"Welcome back, {user.name}!", "success")
        next_url = request.args.get("next") or request.form.get("next")
        if _is_safe_next_url(next_url):
            return redirect(next_url)
        return redirect(url_for("main.dashboard"))

    return render_template("auth/login.html")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("main.dashboard"))

    if request.method == "POST":
        name = (request.form.get("name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        role = (request.form.get("role") or "student").strip()
        department = (request.form.get("department") or "").strip()
        semester_raw = (request.form.get("semester") or "").strip()
        student_id = (request.form.get("student_id") or "").strip().upper() or None

        if role not in ALLOWED_SELF_ROLES:
            flash("Only students and recruiters can self-register.", "danger")
            return render_template("auth/register.html", departments=DEPARTMENTS), 400

        if not name or not email or len(password) < 6:
            flash("Please enter your name, a valid email, and a password (min 6 characters).", "danger")
            return render_template("auth/register.html", departments=DEPARTMENTS), 400

        if User.query.filter_by(email=email).first():
            flash("An account with that email already exists.", "warning")
            return render_template("auth/register.html", departments=DEPARTMENTS), 400

        semester = None
        if role == "student":
            if not department:
                flash("Students must select a department.", "danger")
                return render_template("auth/register.html", departments=DEPARTMENTS), 400
            try:
                semester = int(semester_raw)
                if semester < 1 or semester > 8:
                    raise ValueError
            except ValueError:
                flash("Please choose a valid semester (1–8).", "danger")
                return render_template("auth/register.html", departments=DEPARTMENTS), 400

            if not student_id:
                flash("Please provide your fictional/demo Student ID.", "danger")
                return render_template("auth/register.html", departments=DEPARTMENTS), 400

            if User.query.filter_by(student_id=student_id).first():
                flash("That Student ID is already registered.", "warning")
                return render_template("auth/register.html", departments=DEPARTMENTS), 400
        else:
            department = department or "External"
            student_id = None

        user = User(
            name=name,
            email=email,
            role=role,
            department=department,
            semester=semester,
            student_id=student_id,
            is_active=True,
        )
        user.set_password(password)
        db.session.add(user)
        db.session.flush()

        if role == "student":
            db.session.add(DigitalID(user_id=user.id, is_active=True))
            db.session.add(StudentProfile(user_id=user.id, skills=""))

        db.session.commit()
        login_user(user)
        flash("Account created successfully! Welcome to CampusSphere.", "success")
        return redirect(url_for("main.dashboard"))

    return render_template("auth/register.html", departments=DEPARTMENTS)


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("You have been signed out.", "info")
    return redirect(url_for("main.landing"))
