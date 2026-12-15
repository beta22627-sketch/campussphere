from datetime import datetime
import secrets
from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from decorators import role_required
from extensions import db
from models import CertificateRequest, DigitalID, FeeRecord, Notification, User
from utils import generate_qr_png_bytes, utcnow


one_bp = Blueprint("one", __name__)

CERT_TYPES = ["Bonafide", "Fee", "Transfer"]
CERT_STATUSES = ["Submitted", "Processing", "Approved", "Rejected", "Ready for Collection"]
FEE_STATUSES = ["Pending", "Overdue", "Paid"]


def _generate_application_id() -> str:
    year = utcnow().year
    count = CertificateRequest.query.count() + 1
    while True:
        candidate = f"CR-{year}-{count:04d}"
        if not CertificateRequest.query.filter_by(application_id=candidate).first():
            return candidate
        count += 1


@one_bp.route("/")
@login_required
def index():
    if current_user.role == "admin":
        return redirect(url_for("one.admin_certificates"))
    if current_user.role == "accounts_staff":
        return redirect(url_for("one.fees"))
    if current_user.role == "faculty":
        flash("Faculty can verify student Digital IDs by scanning their QR code.", "info")
        return redirect(url_for("main.dashboard"))
    if current_user.role != "student":
        abort(403)

    certs = (
        CertificateRequest.query.filter_by(user_id=current_user.id)
        .order_by(CertificateRequest.created_at.desc())
        .all()
    )
    fees = (
        FeeRecord.query.filter_by(user_id=current_user.id)
        .order_by(FeeRecord.due_date.asc())
        .all()
    )
    return render_template("one/index.html", certs=certs, fees=fees)


@one_bp.route("/certificates/new", methods=["GET", "POST"])
@role_required("student")
def new_certificate():
    if request.method == "POST":
        cert_type = (request.form.get("cert_type") or "").strip()
        purpose = (request.form.get("purpose") or "").strip()

        if cert_type not in CERT_TYPES:
            flash("Please select a valid certificate type.", "danger")
            return render_template("one/cert_form.html", cert_types=CERT_TYPES), 400
        if len(purpose) < 5:
            flash("Please provide a brief purpose (at least 5 characters).", "danger")
            return render_template("one/cert_form.html", cert_types=CERT_TYPES), 400

        req = CertificateRequest(
            user_id=current_user.id,
            cert_type=cert_type,
            purpose=purpose,
            application_id=_generate_application_id(),
            status="Submitted",
        )
        db.session.add(req)
        db.session.commit()
        flash(f"Certificate request submitted! Application ID: {req.application_id}", "success")
        return redirect(url_for("one.index"))

    return render_template("one/cert_form.html", cert_types=CERT_TYPES)


@one_bp.route("/admin/certificates")
@role_required("admin")
def admin_certificates():
    status_filter = (request.args.get("status") or "").strip()
    query = CertificateRequest.query
    if status_filter in CERT_STATUSES:
        query = query.filter_by(status=status_filter)
    requests_list = query.order_by(CertificateRequest.updated_at.desc()).all()
    return render_template(
        "one/admin_certs.html",
        requests_list=requests_list,
        statuses=CERT_STATUSES,
        status_filter=status_filter,
    )


@one_bp.route("/admin/certificates/<int:req_id>/update", methods=["POST"])
@role_required("admin")
def update_certificate_status(req_id):
    cert_req = db.session.get(CertificateRequest, req_id)
    if not cert_req:
        abort(404)

    new_status = (request.form.get("status") or "").strip()
    remarks = (request.form.get("remarks") or "").strip()

    if new_status not in CERT_STATUSES:
        flash("Invalid status value.", "danger")
        return redirect(url_for("one.admin_certificates"))

    if new_status == "Rejected" and not remarks:
        flash("Please include remarks explaining why the request was rejected.", "warning")
        return redirect(url_for("one.admin_certificates"))

    cert_req.status = new_status
    if remarks:
        cert_req.remarks = remarks
    cert_req.handled_by = current_user.id
    cert_req.updated_at = utcnow()

    db.session.add(
        Notification(
            user_id=cert_req.user_id,
            message=f"Certificate {cert_req.application_id} ({cert_req.cert_type}) is now {new_status}.",
            link=url_for("one.index"),
        )
    )
    db.session.commit()
    flash(f"Updated {cert_req.application_id} to {new_status}.", "success")
    return redirect(url_for("one.admin_certificates"))


@one_bp.route("/fees", methods=["GET", "POST"])
@role_required("student", "accounts_staff", "admin")
def fees():
    if request.method == "POST":
        if current_user.role not in ("accounts_staff", "admin"):
            abort(403)
        user_id_raw = request.form.get("user_id") or ""
        description = (request.form.get("description") or "").strip()
        amount_raw = request.form.get("amount") or ""
        due_date_raw = request.form.get("due_date") or ""
        status = (request.form.get("status") or "Pending").strip()
        receipt_ref = (request.form.get("receipt_ref") or "").strip() or None

        try:
            target_user_id = int(user_id_raw)
            amount = int(amount_raw)
            due_date = datetime.strptime(due_date_raw, "%Y-%m-%d").date()
        except ValueError:
            flash("Invalid student, amount, or due date.", "danger")
            return redirect(url_for("one.fees"))

        student = db.session.get(User, target_user_id)
        if not student or student.role != "student" or amount <= 0 or status not in FEE_STATUSES:
            flash("Please provide a valid student, positive amount, and status.", "danger")
            return redirect(url_for("one.fees"))

        rec = FeeRecord(
            user_id=student.id,
            description=description,
            amount=amount,
            due_date=due_date,
            status=status,
            receipt_ref=receipt_ref,
        )
        db.session.add(rec)
        db.session.add(
            Notification(
                user_id=student.id,
                message=f"New fee record added: {description} (₹{amount} - {status}).",
                link=url_for("one.fees"),
            )
        )
        db.session.commit()
        flash("Fee record added.", "success")
        return redirect(url_for("one.fees"))

    if current_user.role == "student":
        fee_records = (
            FeeRecord.query.filter_by(user_id=current_user.id)
            .order_by(FeeRecord.due_date.asc())
            .all()
        )
        return render_template("one/fees.html", fee_records=fee_records, students=[], statuses=FEE_STATUSES)

    fee_records = FeeRecord.query.order_by(FeeRecord.due_date.asc()).all()
    students = User.query.filter_by(role="student").order_by(User.name.asc()).all()
    return render_template("one/fees.html", fee_records=fee_records, students=students, statuses=FEE_STATUSES)


@one_bp.route("/fees/<int:fee_id>/update", methods=["POST"])
@role_required("accounts_staff", "admin")
def update_fee(fee_id):
    rec = db.session.get(FeeRecord, fee_id)
    if not rec:
        abort(404)
    new_status = (request.form.get("status") or "").strip()
    receipt_ref = (request.form.get("receipt_ref") or "").strip() or None
    if new_status not in FEE_STATUSES:
        flash("Invalid fee status.", "danger")
        return redirect(url_for("one.fees"))
    rec.status = new_status
    if receipt_ref is not None:
        rec.receipt_ref = receipt_ref
    db.session.add(
        Notification(
            user_id=rec.user_id,
            message=f"Fee '{rec.description}' marked {new_status}.",
            link=url_for("one.fees"),
        )
    )
    db.session.commit()
    flash("Fee record updated.", "success")
    return redirect(url_for("one.fees"))


@one_bp.route("/id")
@role_required("student")
def digital_id():
    did = current_user.digital_id
    if not did:
        did = DigitalID(
            user_id=current_user.id,
            qr_token=secrets.token_urlsafe(16),
            is_active=True,
        )
        db.session.add(did)
        db.session.commit()
    verify_url = url_for("one.verify_id", token=did.qr_token, _external=True)
    return render_template("one/digital_id.html", digital_id=did, verify_url=verify_url)


@one_bp.route("/id/qr.png")
@role_required("student")
def digital_id_qr():
    did = current_user.digital_id
    if not did:
        abort(404)
    # Encodes ONLY the opaque verification URL; never PII or fee data.
    verify_url = url_for("one.verify_id", token=did.qr_token, _external=True)
    png = generate_qr_png_bytes(verify_url)
    return Response(png, mimetype="image/png")


@one_bp.route("/verify/<token>")
@role_required("faculty", "admin", "accounts_staff")
def verify_id(token):
    did = DigitalID.query.filter_by(qr_token=token).first()
    if not did:
        return render_template("one/verify.html", digital_id=None, student=None), 404
    # Strictly pass only identity & validity fields (never fee records).
    return render_template("one/verify.html", digital_id=did, student=did.user)
