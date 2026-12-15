from datetime import date, datetime
from flask import (
    Blueprint,
    Response,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import current_user, login_required

from decorators import role_required
from extensions import db
from models import MenuItem, Notification, Order, OrderItem, PickupSlot
from utils import generate_qr_png_bytes, utcnow


bite_bp = Blueprint("bite", __name__)

CART_SESSION_KEY = "bite_cart"
STAFF_ALLOWED_STATUSES = ["Pending", "Preparing", "Ready", "Collected", "Uncollected", "Cancelled"]


def _get_cart() -> dict[str, int]:
    raw = session.get(CART_SESSION_KEY, {})
    return {str(k): int(v) for k, v in raw.items() if int(v) > 0}


def _save_cart(cart: dict[str, int]) -> None:
    session[CART_SESSION_KEY] = cart
    session.modified = True


def _build_cart_summary():
    cart = _get_cart()
    items = []
    total = 0
    if cart:
        menu_map = {
            str(m.id): m
            for m in MenuItem.query.filter(
                MenuItem.id.in_([int(k) for k in cart.keys() if k.isdigit()])
            ).all()
        }
        for mid, qty in cart.items():
            m = menu_map.get(mid)
            if m and m.is_available:
                line_total = m.price * qty
                total += line_total
                items.append({"item": m, "quantity": qty, "line_total": line_total})
    return items, total


def _generate_order_token(prefix: str = "B") -> str:
    base = 1001 + Order.query.count()
    while True:
        candidate = f"{prefix}-{base}"
        if not Order.query.filter_by(token=candidate).first():
            return candidate
        base += 1


def _create_order_atomic(
    slot_id: int,
    cart_qty_map: dict[int, int],
    user_id: int | None,
    is_walkin: bool = False,
    customer_name: str | None = None,
):
    """Create an order inside an immediate SQLite write-locked ORM transaction."""
    if not cart_qty_map:
        return None, "Your cart is empty."

    # Acquire SQLite write lock before reading booked_count via a pure-ORM update on PickupSlot.
    updated_rows = (
        db.session.query(PickupSlot)
        .filter(PickupSlot.id == slot_id)
        .update({PickupSlot.capacity: PickupSlot.capacity}, synchronize_session="fetch")
    )
    if updated_rows == 0:
        db.session.rollback()
        return None, "Selected pickup slot does not exist."

    slot = db.session.get(PickupSlot, slot_id)
    active_orders = (
        db.session.query(Order)
        .filter(Order.slot_id == slot.id, Order.status != "Cancelled")
        .count()
    )
    if active_orders >= slot.capacity:
        db.session.rollback()
        return None, f"Pickup slot {slot.start_time} is full ({slot.capacity}/{slot.capacity})."

    menu_items = (
        db.session.query(MenuItem)
        .filter(MenuItem.id.in_(list(cart_qty_map.keys())))
        .all()
    )
    menu_by_id = {m.id: m for m in menu_items}

    order_items = []
    for mid, qty in cart_qty_map.items():
        if qty <= 0:
            continue
        m = menu_by_id.get(mid)
        if not m:
            db.session.rollback()
            return None, "One of the selected menu items no longer exists."
        if not m.is_available:
            db.session.rollback()
            return None, f"'{m.name}' is currently sold out."
        order_items.append(
            OrderItem(menu_item_id=m.id, quantity=qty, unit_price=m.price)
        )

    if not order_items:
        db.session.rollback()
        return None, "No valid items in order."

    order = Order(
        user_id=user_id,
        slot_id=slot.id,
        token=_generate_order_token("W" if is_walkin else "B"),
        status="Pending",
        payment_note="Pay at counter",
        is_walkin=is_walkin,
        customer_name=customer_name,
    )
    order.items = order_items
    db.session.add(order)
    db.session.commit()
    return order, None


@bite_bp.route("/")
def index():
    return redirect(url_for("bite.scan"))


@bite_bp.route("/scan")
def scan():
    menu_items = MenuItem.query.order_by(MenuItem.category.asc(), MenuItem.name.asc()).all()
    today = date.today()
    slots = (
        PickupSlot.query.filter(PickupSlot.date >= today)
        .order_by(PickupSlot.date.asc(), PickupSlot.start_time.asc())
        .all()
    )
    cart_items, cart_total = _build_cart_summary()
    return render_template(
        "bite/scan.html",
        menu_items=menu_items,
        slots=slots,
        cart_items=cart_items,
        cart_total=cart_total,
    )


@bite_bp.route("/qr")
def canteen_qr():
    scan_url = url_for("bite.scan", _external=True)
    png = generate_qr_png_bytes(scan_url)
    return Response(png, mimetype="image/png")


@bite_bp.route("/cart/add", methods=["POST"])
def add_to_cart():
    item_id_raw = request.form.get("menu_item_id") or ""
    qty_raw = request.form.get("quantity") or "1"
    if not item_id_raw.isdigit():
        flash("Invalid menu item.", "danger")
        return redirect(url_for("bite.scan"))

    item = db.session.get(MenuItem, int(item_id_raw))
    if not item or not item.is_available:
        flash("Item is unavailable.", "warning")
        return redirect(url_for("bite.scan"))

    try:
        qty = max(1, min(10, int(qty_raw)))
    except ValueError:
        qty = 1

    cart = _get_cart()
    key = str(item.id)
    cart[key] = min(10, cart.get(key, 0) + qty)
    _save_cart(cart)
    flash(f"Added {item.name} to your cart.", "success")
    return redirect(url_for("bite.scan"))


@bite_bp.route("/cart/update", methods=["POST"])
def update_cart():
    item_id_raw = request.form.get("menu_item_id") or ""
    action = request.form.get("action") or "remove"
    cart = _get_cart()
    if item_id_raw in cart:
        if action == "inc":
            cart[item_id_raw] = min(10, cart[item_id_raw] + 1)
        elif action == "dec":
            cart[item_id_raw] -= 1
            if cart[item_id_raw] <= 0:
                cart.pop(item_id_raw, None)
        else:
            cart.pop(item_id_raw, None)
        _save_cart(cart)
    return redirect(url_for("bite.scan"))


@bite_bp.route("/cart/clear", methods=["POST"])
def clear_cart():
    _save_cart({})
    flash("Cart cleared.", "info")
    return redirect(url_for("bite.scan"))


@bite_bp.route("/order", methods=["POST"])
@login_required
def place_order():
    slot_id_raw = request.form.get("slot_id") or ""
    if not slot_id_raw.isdigit():
        flash("Please select a valid pickup slot.", "danger")
        return redirect(url_for("bite.scan"))

    cart = _get_cart()
    if not cart:
        flash("Add at least one item to your cart before ordering.", "warning")
        return redirect(url_for("bite.scan"))

    qty_map = {int(k): int(v) for k, v in cart.items() if k.isdigit() and int(v) > 0}
    order, err = _create_order_atomic(
        slot_id=int(slot_id_raw),
        cart_qty_map=qty_map,
        user_id=current_user.id,
        is_walkin=False,
        customer_name=current_user.name,
    )
    if err:
        flash(err, "danger")
        return redirect(url_for("bite.scan"))

    _save_cart({})
    flash(f"Order confirmed! Token: {order.token}. Pay at counter during pickup.", "success")
    return redirect(url_for("bite.order_status", order_id=order.id))


@bite_bp.route("/orders")
@login_required
def my_orders():
    orders = (
        Order.query.filter_by(user_id=current_user.id)
        .order_by(Order.created_at.desc())
        .all()
    )
    return render_template("bite/my_orders.html", orders=orders)


def _authorize_order_view(order: Order):
    if current_user.role in ("canteen_staff", "admin"):
        return
    if order.user_id != current_user.id:
        abort(403)


@bite_bp.route("/order/<int:order_id>")
@login_required
def order_status(order_id):
    order = db.session.get(Order, order_id)
    if not order:
        abort(404)
    _authorize_order_view(order)
    return render_template("bite/order_status.html", order=order)


@bite_bp.route("/api/order/<int:order_id>/status")
@login_required
def order_status_json(order_id):
    order = db.session.get(Order, order_id)
    if not order:
        return jsonify({"error": "Not found"}), 404
    _authorize_order_view(order)
    return jsonify(
        {
            "id": order.id,
            "token": order.token,
            "status": order.status,
            "slot": f"{order.slot.start_time} ({order.slot.date})",
            "payment_note": order.payment_note,
            "total": order.total_amount,
        }
    )


@bite_bp.route("/order/<int:order_id>/cancel", methods=["POST"])
@login_required
def cancel_order(order_id):
    order = db.session.get(Order, order_id)
    if not order:
        abort(404)
    if order.user_id != current_user.id and current_user.role not in ("canteen_staff", "admin"):
        abort(403)
    if order.status != "Pending":
        flash("Only Pending orders can be cancelled.", "warning")
        return redirect(url_for("bite.order_status", order_id=order.id))

    order.status = "Cancelled"
    db.session.commit()
    flash(f"Order {order.token} cancelled and slot freed.", "info")
    return redirect(url_for("bite.order_status", order_id=order.id))


# ---------------------------------------------------------------------------
# Staff Dashboard, Menu/Slot CRUD, Walk-ins & Analytics
# ---------------------------------------------------------------------------


@bite_bp.route("/staff")
@role_required("canteen_staff", "admin")
def staff_dashboard():
    today = date.today()
    slots = (
        PickupSlot.query.filter(PickupSlot.date >= today)
        .order_by(PickupSlot.date.asc(), PickupSlot.start_time.asc())
        .all()
    )
    menu_items = MenuItem.query.order_by(MenuItem.category.asc(), MenuItem.name.asc()).all()

    orders_by_slot = []
    for s in slots:
        slot_orders = (
            Order.query.filter_by(slot_id=s.id)
            .order_by(Order.created_at.asc())
            .all()
        )
        orders_by_slot.append({"slot": s, "orders": slot_orders})

    # Analytics: orders per slot & average Pending -> Ready duration
    ready_orders = Order.query.filter(Order.ready_at.isnot(None)).all()
    avg_prep_mins = None
    if ready_orders:
        total_secs = sum((o.ready_at - o.created_at).total_seconds() for o in ready_orders)
        avg_prep_mins = round((total_secs / len(ready_orders)) / 60.0, 1)

    return render_template(
        "bite/staff_dashboard.html",
        orders_by_slot=orders_by_slot,
        slots=slots,
        menu_items=menu_items,
        avg_prep_mins=avg_prep_mins,
        ready_sample_count=len(ready_orders),
        today=today,
    )


@bite_bp.route("/staff/order/<int:order_id>/status", methods=["POST"])
@role_required("canteen_staff", "admin")
def staff_update_order_status(order_id):
    order = db.session.get(Order, order_id)
    if not order:
        abort(404)
    new_status = (request.form.get("status") or "").strip()
    if new_status not in STAFF_ALLOWED_STATUSES:
        flash("Invalid order status.", "danger")
        return redirect(url_for("bite.staff_dashboard"))

    order.status = new_status
    if new_status == "Ready" and order.ready_at is None:
        order.ready_at = utcnow()

    if order.user_id:
        db.session.add(
            Notification(
                user_id=order.user_id,
                message=f"CampusBite order {order.token} is now {new_status}.",
                link=url_for("bite.order_status", order_id=order.id),
            )
        )
    db.session.commit()
    flash(f"Order {order.token} moved to {new_status}.", "success")
    return redirect(url_for("bite.staff_dashboard"))


@bite_bp.route("/staff/walkin", methods=["POST"])
@role_required("canteen_staff", "admin")
def staff_walkin_order():
    slot_id_raw = request.form.get("slot_id") or ""
    menu_item_id_raw = request.form.get("menu_item_id") or ""
    qty_raw = request.form.get("quantity") or "1"
    customer_name = (request.form.get("customer_name") or "Walk-in Customer").strip()

    if not slot_id_raw.isdigit() or not menu_item_id_raw.isdigit():
        flash("Select a valid slot and menu item for walk-in order.", "danger")
        return redirect(url_for("bite.staff_dashboard"))

    try:
        qty = max(1, min(10, int(qty_raw)))
    except ValueError:
        qty = 1

    order, err = _create_order_atomic(
        slot_id=int(slot_id_raw),
        cart_qty_map={int(menu_item_id_raw): qty},
        user_id=None,
        is_walkin=True,
        customer_name=customer_name,
    )
    if err:
        flash(err, "danger")
    else:
        flash(f"Walk-in order created! Token: {order.token} (Pay at counter).", "success")
    return redirect(url_for("bite.staff_dashboard"))


@bite_bp.route("/staff/menu/create", methods=["POST"])
@role_required("canteen_staff", "admin")
def staff_create_menu():
    name = (request.form.get("name") or "").strip()
    category = (request.form.get("category") or "Meals").strip()
    price_raw = request.form.get("price") or ""
    try:
        price = int(price_raw)
    except ValueError:
        price = 0

    if not name or price <= 0:
        flash("Provide a valid item name and positive price.", "danger")
        return redirect(url_for("bite.staff_dashboard"))

    db.session.add(MenuItem(name=name, price=price, category=category, is_available=True))
    db.session.commit()
    flash(f"Added menu item '{name}' (₹{price}).", "success")
    return redirect(url_for("bite.staff_dashboard"))


@bite_bp.route("/staff/menu/<int:item_id>/toggle", methods=["POST"])
@role_required("canteen_staff", "admin")
def staff_toggle_menu(item_id):
    item = db.session.get(MenuItem, item_id)
    if not item:
        abort(404)
    item.is_available = not item.is_available
    db.session.commit()
    flash(
        f"'{item.name}' marked {'Available' if item.is_available else 'Sold Out'}.",
        "info",
    )
    return redirect(url_for("bite.staff_dashboard"))


@bite_bp.route("/staff/slots/create", methods=["POST"])
@role_required("canteen_staff", "admin")
def staff_create_slot():
    date_raw = request.form.get("date") or ""
    start_time = (request.form.get("start_time") or "").strip()
    cap_raw = request.form.get("capacity") or "10"
    try:
        slot_date = datetime.strptime(date_raw, "%Y-%m-%d").date()
        capacity = int(cap_raw)
    except ValueError:
        flash("Invalid date or capacity.", "danger")
        return redirect(url_for("bite.staff_dashboard"))

    if not start_time or capacity < 1:
        flash("Provide a start time and capacity >= 1.", "danger")
        return redirect(url_for("bite.staff_dashboard"))

    db.session.add(PickupSlot(date=slot_date, start_time=start_time, capacity=capacity))
    db.session.commit()
    flash(f"Created pickup slot {start_time} on {slot_date} (capacity {capacity}).", "success")
    return redirect(url_for("bite.staff_dashboard"))


@bite_bp.route("/staff/slots/<int:slot_id>/update", methods=["POST"])
@role_required("canteen_staff", "admin")
def staff_update_slot(slot_id):
    slot = db.session.get(PickupSlot, slot_id)
    if not slot:
        abort(404)
    cap_raw = request.form.get("capacity") or ""
    try:
        new_cap = int(cap_raw)
    except ValueError:
        new_cap = 0
    if new_cap < 1:
        flash("Capacity must be at least 1.", "danger")
        return redirect(url_for("bite.staff_dashboard"))
    slot.capacity = new_cap
    db.session.commit()
    flash(f"Updated slot {slot.start_time} capacity to {new_cap}.", "success")
    return redirect(url_for("bite.staff_dashboard"))
