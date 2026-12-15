from datetime import datetime, timezone
import secrets
from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from extensions import db


def utcnow():
    """Return naive UTC datetime for consistent SQLite storage and comparisons."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ---------------------------------------------------------------------------
# Shared Models
# ---------------------------------------------------------------------------


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(160), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(32), nullable=False, default="student", index=True)
    department = db.Column(db.String(64), nullable=True)
    semester = db.Column(db.Integer, nullable=True)
    student_id = db.Column(db.String(40), unique=True, nullable=True)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    # Relationships
    notifications = db.relationship(
        "Notification", back_populates="user", cascade="all, delete-orphan"
    )
    digital_id = db.relationship(
        "DigitalID", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    student_profile = db.relationship(
        "StudentProfile", back_populates="user", uselist=False, cascade="all, delete-orphan"
    )

    def set_password(self, raw_password: str) -> None:
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password: str) -> bool:
        return check_password_hash(self.password_hash, raw_password)

    @property
    def unread_notifications_count(self) -> int:
        return Notification.query.filter_by(user_id=self.id, is_read=False).count()

    @property
    def recent_notifications(self):
        return (
            Notification.query.filter_by(user_id=self.id)
            .order_by(Notification.created_at.desc())
            .limit(6)
            .all()
        )


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    message = db.Column(db.String(300), nullable=False)
    link = db.Column(db.String(255), nullable=True)
    is_read = db.Column(db.Boolean, default=False, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    user = db.relationship("User", back_populates="notifications")


# ---------------------------------------------------------------------------
# CampusBite Models
# ---------------------------------------------------------------------------


class MenuItem(db.Model):
    __tablename__ = "menu_items"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    price = db.Column(db.Integer, nullable=False)  # INR whole rupees
    is_available = db.Column(db.Boolean, default=True, nullable=False)
    category = db.Column(db.String(64), nullable=False, default="Meals")


class PickupSlot(db.Model):
    __tablename__ = "pickup_slots"

    id = db.Column(db.Integer, primary_key=True)
    date = db.Column(db.Date, nullable=False)
    start_time = db.Column(db.String(16), nullable=False)  # e.g., "12:30"
    capacity = db.Column(db.Integer, nullable=False, default=10)

    orders = db.relationship("Order", back_populates="slot")

    @property
    def booked_count(self) -> int:
        return Order.query.filter(
            Order.slot_id == self.id, Order.status != "Cancelled"
        ).count()

    @property
    def remaining(self) -> int:
        return max(0, self.capacity - self.booked_count)

    @property
    def is_full(self) -> bool:
        return self.booked_count >= self.capacity


class Order(db.Model):
    __tablename__ = "orders"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    slot_id = db.Column(
        db.Integer, db.ForeignKey("pickup_slots.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    token = db.Column(db.String(20), unique=True, nullable=False, index=True)
    status = db.Column(db.String(24), nullable=False, default="Pending", index=True)
    payment_note = db.Column(db.String(64), nullable=False, default="Pay at counter")
    is_walkin = db.Column(db.Boolean, default=False, nullable=False)
    customer_name = db.Column(db.String(120), nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    ready_at = db.Column(db.DateTime, nullable=True)

    user = db.relationship("User", foreign_keys=[user_id])
    slot = db.relationship("PickupSlot", back_populates="orders")
    items = db.relationship(
        "OrderItem", back_populates="order", cascade="all, delete-orphan"
    )

    @property
    def total_amount(self) -> int:
        return sum(item.quantity * item.unit_price for item in self.items)


class OrderItem(db.Model):
    __tablename__ = "order_items"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(
        db.Integer, db.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False
    )
    menu_item_id = db.Column(
        db.Integer, db.ForeignKey("menu_items.id", ondelete="RESTRICT"), nullable=False
    )
    quantity = db.Column(db.Integer, nullable=False, default=1)
    unit_price = db.Column(db.Integer, nullable=False)

    order = db.relationship("Order", back_populates="items")
    menu_item = db.relationship("MenuItem")


# ---------------------------------------------------------------------------
# CampusHub Models
# ---------------------------------------------------------------------------


class Notice(db.Model):
    __tablename__ = "notices"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    body = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(32), nullable=False, default="General", index=True)
    department = db.Column(db.String(64), nullable=True, index=True)
    semester = db.Column(db.Integer, nullable=True, index=True)
    deadline = db.Column(db.DateTime, nullable=True, index=True)
    source_url = db.Column(db.String(300), nullable=True)
    priority = db.Column(db.String(16), nullable=False, default="Normal")
    author_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)

    author = db.relationship("User", foreign_keys=[author_id])
    history = db.relationship(
        "NoticeHistory",
        back_populates="notice",
        cascade="all, delete-orphan",
        order_by="NoticeHistory.changed_at.desc()",
    )


class NoticeHistory(db.Model):
    __tablename__ = "notice_history"

    id = db.Column(db.Integer, primary_key=True)
    notice_id = db.Column(
        db.Integer, db.ForeignKey("notices.id", ondelete="CASCADE"), nullable=False
    )
    change_summary = db.Column(db.String(300), nullable=False)
    changed_by = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    changed_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    notice = db.relationship("Notice", back_populates="history")
    editor = db.relationship("User", foreign_keys=[changed_by])


class UserTask(db.Model):
    __tablename__ = "user_tasks"
    __table_args__ = (
        db.UniqueConstraint("user_id", "notice_id", name="uq_user_notice_task"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    notice_id = db.Column(
        db.Integer, db.ForeignKey("notices.id", ondelete="CASCADE"), nullable=False
    )
    is_completed = db.Column(db.Boolean, default=False, nullable=False)
    completed_at = db.Column(db.DateTime, nullable=True)

    user = db.relationship("User")
    notice = db.relationship("Notice")


# ---------------------------------------------------------------------------
# CampusOne Models
# ---------------------------------------------------------------------------


class CertificateRequest(db.Model):
    __tablename__ = "certificate_requests"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    cert_type = db.Column(db.String(32), nullable=False)  # Bonafide, Fee, Transfer
    purpose = db.Column(db.String(300), nullable=False)
    application_id = db.Column(db.String(32), unique=True, nullable=False, index=True)
    status = db.Column(db.String(32), nullable=False, default="Submitted", index=True)
    remarks = db.Column(db.String(300), nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False)
    handled_by = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    student = db.relationship("User", foreign_keys=[user_id])
    handler = db.relationship("User", foreign_keys=[handled_by])


class FeeRecord(db.Model):
    __tablename__ = "fee_records"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    description = db.Column(db.String(200), nullable=False)
    amount = db.Column(db.Integer, nullable=False)
    due_date = db.Column(db.Date, nullable=False)
    status = db.Column(db.String(16), nullable=False, default="Pending")  # Paid/Pending/Overdue
    receipt_ref = db.Column(db.String(64), nullable=True)

    student = db.relationship("User", foreign_keys=[user_id])


class DigitalID(db.Model):
    __tablename__ = "digital_ids"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    qr_token = db.Column(
        db.String(64),
        unique=True,
        nullable=False,
        default=lambda: secrets.token_urlsafe(16),
        index=True,
    )
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    issued_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    user = db.relationship("User", back_populates="digital_id")


# ---------------------------------------------------------------------------
# InternTrust Models
# ---------------------------------------------------------------------------


class StudentProfile(db.Model):
    __tablename__ = "student_profiles"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    skills = db.Column(db.String(500), nullable=False, default="")
    interests = db.Column(db.String(300), nullable=True)
    resume_link = db.Column(db.String(300), nullable=True)

    user = db.relationship("User", back_populates="student_profile")


class Internship(db.Model):
    __tablename__ = "internships"

    id = db.Column(db.Integer, primary_key=True)
    recruiter_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    company = db.Column(db.String(140), nullable=False)
    title = db.Column(db.String(160), nullable=False)
    description = db.Column(db.Text, nullable=False)
    required_skills = db.Column(db.String(300), nullable=False)
    eligible_branches = db.Column(db.String(120), nullable=False, default="All")
    stipend = db.Column(db.String(64), nullable=False)
    duration = db.Column(db.String(64), nullable=False)
    location = db.Column(db.String(120), nullable=False)
    deadline = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="Pending", index=True)
    reviewer_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    review_note = db.Column(db.String(300), nullable=True)
    company_website = db.Column(db.String(255), nullable=True)
    contact_email = db.Column(db.String(160), nullable=True)
    checklist_json = db.Column(db.Text, nullable=True)
    scam_flags_json = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    recruiter = db.relationship("User", foreign_keys=[recruiter_id])
    reviewer = db.relationship("User", foreign_keys=[reviewer_id])
    applications = db.relationship(
        "Application", back_populates="internship", cascade="all, delete-orphan"
    )
    reports = db.relationship(
        "ListingReport", back_populates="internship", cascade="all, delete-orphan"
    )


class Application(db.Model):
    __tablename__ = "applications"
    __table_args__ = (
        db.UniqueConstraint("user_id", "internship_id", name="uq_student_internship_app"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    internship_id = db.Column(
        db.Integer, db.ForeignKey("internships.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status = db.Column(db.String(24), nullable=False, default="Applied")
    applied_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    student = db.relationship("User", foreign_keys=[user_id])
    internship = db.relationship("Internship", back_populates="applications")


class ListingReport(db.Model):
    __tablename__ = "listing_reports"

    id = db.Column(db.Integer, primary_key=True)
    internship_id = db.Column(
        db.Integer, db.ForeignKey("internships.id", ondelete="CASCADE"), nullable=False, index=True
    )
    reported_by = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    reason = db.Column(db.String(300), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="Open")
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    internship = db.relationship("Internship", back_populates="reports")
    reporter = db.relationship("User", foreign_keys=[reported_by])
