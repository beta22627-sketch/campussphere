# CampusSphere

*One campus. One login. Zero unnecessary waiting.*

CampusSphere is a ₹0 local hackathon prototype unifying four campus workflows under a single login, SQLite database (`instance/campussphere.db`), and role-aware dashboard:

1. **CampusBite** (`/bite`): QR-accessible canteen menu, session cart, capacity-capped pickup slots enforced inside SQLite transactions, digital tokens with 10s live polling, walk-in counter orders, and "Pay at counter" workflow.
2. **CampusHub** (`/hub`): Faculty/admin-published notices filtered by department & semester, change history (`NoticeHistory`) with student alerts, deadline countdowns, task completion tracking, weekly digest, and manual `.ics` calendar exports.
3. **CampusOne** (`/one`): Certificate requests (`Bonafide`, `Fee`, `Transfer`) with status timeline and admin review, fee status dashboard (`accounts_staff` + student view), and demonstration Digital ID with opaque QR verification restricted to authorized staff.
4. **InternTrust** (`/intern`): Recruiter internship submissions with automated scam-risk heuristic warnings, placement officer moderation checklist, student skill-overlap matching (`matched / required * 100`), 1-click applications, and suspicious listing reports.

---

## Setup & Run Locally

Requirements: Python 3.11+ (tested on Python 3.13.7).

```powershell
cd campussphere
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000` in your browser. On first startup, `app.py` automatically creates `instance/campussphere.db` and seeds fictional demo accounts and records.

Run automated tests:

```powershell
.\.venv\Scripts\pytest.exe -v
```

---

## Seed Accounts (Fictional Demo Data)

| Role | Email | Password |
|---|---|---|
| Admin | `admin@campus.test` | `Admin@123` |
| Student (CSE Sem 5) | `student@campus.test` | `Student@123` |
| Faculty | `faculty@campus.test` | `Faculty@123` |
| Canteen Staff | `canteen@campus.test` | `Canteen@123` |
| Accounts Staff | `accounts@campus.test` | `Accounts@123` |
| Placement Officer | `placement@campus.test` | `Placement@123` |
| Recruiter | `recruiter@campus.test` | `Recruiter@123` |

---

## Honest Prototype Limitations

This is a prototype built on hypotheses. It has **no measured reduction** in waiting time or missed deadlines, uses **fictional data**, depends on **staff adoption** (faculty posting notices, canteen staff updating orders, officers reviewing listings), and its **digital IDs and certificates are demonstration-only** (carrying no official institutional validity).

Existing products (such as DigiLocker, Google Classroom, Internshala, and campus mobile-ordering systems) already cover parts of this space. The proposed differentiator is a lightweight, ₹0-cost, campus-specific integrated workflow.

---

## 2-Minute Demo Script

1. **Landing & Login (`0:00–0:20`)**: Show `/` ("One campus. One login. Zero unnecessary waiting."), sign in as `student@campus.test` (`CSE Sem 5`) to show the unified `/dashboard`.
2. **CampusHub (`0:20–0:45`)**: Open `/hub`, show the CSE Sem 5 Exam Registration notice countdown, click `.ics` export, and mark it completed.
3. **CampusBite (`0:45–1:15`)**: Open `/bite/scan` (and `/bite/qr`), add Masala dosa to cart, book the `12:30` slot, receive a `B-XXXX` token, and show live status update when `canteen@campus.test` moves it to `Ready`.
4. **CampusOne (`1:15–1:40`)**: Request a Bonafide certificate, switch to `admin@campus.test` to approve & mark `Ready for Collection` (creating a student notification), and open `/one/id` to verify the opaque QR URL works only for logged-in `faculty`/`admin`/`accounts_staff`.
5. **InternTrust & Admin Overview (`1:40–2:00`)**: Show the `67%` skill-overlap match on the College-reviewed Web Development internship (`html, css` vs `html, css, javascript`), and finish on the Admin `/dashboard` showing live counts across all 4 modules.
