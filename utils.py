from datetime import datetime, timedelta, timezone
from io import BytesIO
import re
import qrcode


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def compute_deadline_info(deadline, now=None):
    """Compute human-friendly countdown label and urgency badge for a notice deadline."""
    if deadline is None:
        return {"label": "No deadline", "badge": "secondary", "is_overdue": False, "seconds_left": None}

    now = now or utcnow()
    delta = deadline - now
    total_seconds = int(delta.total_seconds())

    if total_seconds < 0:
        overdue_days = abs(total_seconds) // 86400
        if overdue_days == 0:
            label = "Overdue (today)"
        elif overdue_days == 1:
            label = "Overdue by 1 day"
        else:
            label = f"Overdue by {overdue_days} days"
        return {"label": label, "badge": "danger", "is_overdue": True, "seconds_left": total_seconds}

    days = total_seconds // 86400
    hours = (total_seconds % 86400) // 3600
    if days == 0:
        if hours <= 1:
            mins = max(1, (total_seconds % 3600) // 60)
            label = f"{mins} min left"
        else:
            label = f"{hours} hours left"
        return {"label": label, "badge": "danger", "is_overdue": False, "seconds_left": total_seconds}
    if days == 1:
        return {"label": "1 day left", "badge": "warning", "is_overdue": False, "seconds_left": total_seconds}
    badge = "warning" if days <= 3 else "info"
    return {"label": f"{days} days left", "badge": badge, "is_overdue": False, "seconds_left": total_seconds}


def _ics_escape(value: str) -> str:
    """Escape special characters according to RFC 5545."""
    if not value:
        return ""
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def build_notice_ics(notice, detail_url: str = "") -> str:
    """Manually construct a valid RFC 5545 .ics calendar reminder for a notice."""
    now_str = utcnow().strftime("%Y%m%dT%H%M%SZ")
    start_dt = notice.deadline or notice.created_at
    end_dt = start_dt + timedelta(hours=1)
    dt_start = start_dt.strftime("%Y%m%dT%H%M%SZ")
    dt_end = end_dt.strftime("%Y%m%dT%H%M%SZ")

    desc_parts = [notice.body or ""]
    if notice.source_url:
        desc_parts.append(f"Source: {notice.source_url}")
    if detail_url:
        desc_parts.append(f"Portal link: {detail_url}")
    description = "\n\n".join(part for part in desc_parts if part)

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//CampusSphere//CampusHub//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:campussphere-notice-{notice.id}@campussphere.local",
        f"DTSTAMP:{now_str}",
        f"DTSTART:{dt_start}",
        f"DTEND:{dt_end}",
        f"SUMMARY:{_ics_escape(notice.title)}",
        f"DESCRIPTION:{_ics_escape(description)}",
        f"CATEGORIES:{_ics_escape(notice.category)}",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return "\r\n".join(lines) + "\r\n"


def normalize_skills(raw: str) -> list[str]:
    """Normalize comma-separated skills into deduplicated lowercase tokens."""
    if not raw:
        return []
    seen = []
    for part in raw.split(","):
        token = re.sub(r"\s+", " ", part.strip().lower())
        if token and token not in seen:
            seen.append(token)
    return seen


def normalize_skills_str(raw: str) -> str:
    return ", ".join(normalize_skills(raw))


def compute_skill_match(student_skills_raw: str, required_skills_raw: str) -> dict:
    """Deterministic skill overlap percentage: matched / total_required * 100."""
    student_set = set(normalize_skills(student_skills_raw))
    required_list = normalize_skills(required_skills_raw)
    if not required_list:
        return {"score": None, "matched": [], "missing": [], "total_required": 0}

    matched = [s for s in required_list if s in student_set]
    missing = [s for s in required_list if s not in student_set]
    score = round((len(matched) / len(required_list)) * 100)
    return {
        "score": score,
        "matched": matched,
        "missing": missing,
        "total_required": len(required_list),
    }


FREE_EMAIL_DOMAINS = (
    "@gmail.com",
    "@yahoo.com",
    "@hotmail.com",
    "@outlook.com",
    "@rediffmail.com",
)


def check_scam_risk(
    company: str,
    title: str,
    description: str,
    stipend: str,
    contact_email: str = "",
    company_website: str = "",
) -> list[str]:
    """Rule-based scam-risk heuristic checker. Flags warnings for officer review; not proof."""
    warnings = []
    text = f"{title or ''} {description or ''} {stipend or ''}".lower()

    fee_patterns = [
        "registration fee",
        "security deposit",
        "pay to join",
        "pay to apply",
        "training fee",
        "kit fee",
        "refundable deposit",
        "processing fee",
    ]
    matched_fee_terms = [p for p in fee_patterns if p in text]
    if matched_fee_terms:
        warnings.append(
            f"Mentions upfront payment/fee terms ({', '.join(matched_fee_terms)})."
        )

    if not (company_website or "").strip():
        warnings.append("Missing company website URL.")

    email_clean = (contact_email or "").strip().lower()
    if email_clean and any(email_clean.endswith(dom) for dom in FREE_EMAIL_DOMAINS):
        warnings.append(f"Uses personal/free email domain ({email_clean}).")
    elif not email_clean:
        warnings.append("No recruiter contact email provided on listing.")

    # Unrealistic stipend heuristic for student internships (e.g., >= ₹1,00,000/month)
    nums = re.findall(r"(?:₹|rs\.?|inr)?\s*(\d[\d,]{4,})", stipend or "", re.IGNORECASE)
    for raw_num in nums:
        try:
            val = int(raw_num.replace(",", ""))
            if val >= 100000:
                warnings.append(f"Unusually high stipend claim ({stipend}). Verify authenticity.")
                break
        except ValueError:
            pass

    if "whatsapp only" in text or "telegram only" in text:
        warnings.append("Requests off-platform messaging only (WhatsApp/Telegram).")

    return warnings


def generate_qr_png_bytes(payload: str) -> bytes:
    """Return PNG bytes for a QR code encoding the given payload string."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=3,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
