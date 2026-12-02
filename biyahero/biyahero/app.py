"""Biyahero web app (Flask). Routes only: all rules live in service.py."""
import os
import secrets
from functools import wraps

from flask import (Flask, abort, flash, jsonify, redirect, render_template,
                   request, session, url_for)

from exceptions import BiyaheroError, InvalidInputError
from service import (MAX_CAPACITY, MAX_SEATS_PER_BOOKING, TRIP_SPEEDS,
                     BiyaheroService)


def _secret_key():
    """A random key made on first run. Anyone who knows it could forge a
    login and act as another user, so it is never written in the code."""
    if os.environ.get("BIYAHERO_SECRET"):
        return os.environ["BIYAHERO_SECRET"]
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "secret_key.txt")
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as file:
            file.write(secrets.token_hex(32))
    with open(path, "r", encoding="utf-8") as file:
        return file.read().strip()


app = Flask(__name__)
app.secret_key = _secret_key()                       # needed for session/flash
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
ADMIN_PASSWORD = "admin123"                          # change before demo!

service = BiyaheroService()
service.ensure_admin(ADMIN_PASSWORD)     # admin account: username "admin"


# ---------- helpers ----------
def _safe_next(target):
    """Only allow redirects to pages on this site."""
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return url_for("home")


def _stop_choices():
    """Stops shown in the route dropdowns."""
    try:
        return service.list_stops()
    except BiyaheroError as err:
        flash(str(err), "error")
        return []


def _form_stop_ids(form):
    """Start, the stop points in between, then the end."""
    start, end = form.get("route_from"), form.get("route_to")
    if not start or not end:
        raise InvalidInputError("Please choose where the route starts and ends.")
    return [start, *[v for v in form.getlist("route_via") if v], end]


def login_required(view):
    """Only logged-in users (passengers or admin) may open the page."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("username"):
            flash("Please log in or register first.", "error")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapper


def admin_required(view):
    """Only logged-in admins may open the page."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        if not session.get("is_admin"):
            flash("Please log in as admin first.", "error")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapper


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


@app.before_request
def check_csrf():
    """Every change must come from our own pages, not from another website."""
    if request.method == "POST":
        sent = (request.form.get("csrf_token")
                or request.headers.get("X-CSRF-Token") or "")
        if not secrets.compare_digest(sent.encode(),
                                      session.get("csrf", "").encode()
                                      ) or not sent:
            abort(400, "This page expired. Go back, reload it and try again.")


@app.context_processor
def inject_user():
    """Makes 'is_admin' and 'current_user' available in every template."""
    return {"is_admin": session.get("is_admin", False),
            "current_user": session.get("username"),
            "max_capacity": MAX_CAPACITY,
            "csrf_token": csrf_token}


# ---------- register / login ----------
@app.route("/register", methods=["GET", "POST"])
def register():
    if session.get("username"):
        return redirect(url_for("home"))
    form = request.form
    if request.method == "POST":
        try:
            username = service.register_user(form.get("username"),
                                             form.get("password"),
                                             form.get("confirm"))
            flash(f"Account created! Welcome, {username}. Please log in.",
                  "success")
            return redirect(url_for("login", next=request.args.get("next", "")))
        except BiyaheroError as err:
            flash(str(err), "error")
    return render_template("register.html", form=form)


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        try:
            user = service.authenticate(request.form.get("username"),
                                        request.form.get("password"))
            session.clear()
            session["user_id"] = user["user_id"]
            session["username"] = user["username"]
            session["is_admin"] = user["is_admin"]
            flash(f"Welcome back, {user['username']}!", "success")
            return redirect(_safe_next(request.args.get("next", "")))
        except BiyaheroError as err:
            flash(str(err), "error")
    return render_template("login.html", form=request.form)


@app.route("/logout")
def logout():
    session.clear()
    flash("Logged out.", "success")
    return redirect(url_for("home"))


# ---------- passenger pages ----------
@app.route("/")
def home():
    try:
        buses = service.list_buses()
    except BiyaheroError as err:
        flash(str(err), "error")
        buses = []
    return render_template("buses.html", buses=buses)


@app.route("/stops")
def stops():
    try:
        items = service.list_stops()
    except BiyaheroError as err:
        flash(str(err), "error")
        items = []
    return render_template("stops.html", stops=items)


@app.route("/distances")
def distances():
    try:
        table = service.distance_table()
        stop_list = service.list_stops()
        route_km = service.route_lengths()
    except BiyaheroError as err:
        flash(str(err), "error")
        table, stop_list, route_km = [], [], {}
    return render_template("distances.html", table=table, stops=stop_list,
                           route_km=route_km)


@app.route("/book/<bus_id>", methods=["GET", "POST"])
@login_required
def book(bus_id):
    try:
        bus = service.get_bus(bus_id)
    except BiyaheroError as err:
        flash(str(err), "error")
        return redirect(url_for("home"))

    if request.method == "POST":
        name = request.form.get("passenger_name", "").strip()
        seats = request.form.getlist("seats")
        try:
            service.book_seats(bus_id, seats, name or session["username"],
                               user_id=session["user_id"])
            chosen = ", ".join(sorted(seats, key=int))
            flash(f"Booked seat {chosen} on {bus.name}!", "success")
            return redirect(url_for("bookings"))
        except BiyaheroError as err:
            flash(str(err), "error")
            bus = service.get_bus(bus_id)        # refresh seats_left
    return render_template("book.html", bus=bus, seats=_seat_data(bus),
                           max_seats=MAX_SEATS_PER_BOOKING)


def _seat_data(bus):
    """Which seats are taken. Passenger names are only sent to the admin,
    or to the person who made that booking."""
    taken = service.taken_seats(bus.bus_id)
    names = {n: b["passenger_name"] for n, b in taken.items()
             if session.get("is_admin") or b["user_id"] == session["user_id"]}
    mine = [n for n, b in taken.items() if b["user_id"] == session["user_id"]]
    return {"capacity": bus.capacity, "taken": sorted(taken),
            "mine": sorted(mine), "names": names,
            "seats_left": bus.seats_left}


@app.route("/api/buses/<bus_id>/seats")
@login_required
def api_seats(bus_id):
    try:
        return jsonify(_seat_data(service.get_bus(bus_id)))
    except BiyaheroError as err:
        return jsonify(error=str(err)), 404


@app.route("/bookings")
@login_required
def bookings():
    try:
        # passengers get only their own bookings; the admin gets all of them
        owner = None if session.get("is_admin") else session["user_id"]
        items = service.list_bookings(user_id=owner)
        names = {b.bus_id: b.name for b in service.list_buses()}
    except BiyaheroError as err:
        flash(str(err), "error")
        items, names = [], {}
    return render_template("bookings.html", bookings=items, bus_names=names)


@app.route("/bookings/<int:booking_id>/cancel", methods=["POST"])
@login_required
def cancel_booking(booking_id):
    try:
        service.cancel_booking(booking_id, user_id=session["user_id"],
                               is_admin=session.get("is_admin", False))
        flash("Booking cancelled.", "success")
    except BiyaheroError as err:
        flash(str(err), "error")
    return redirect(url_for("bookings"))


# ---------- live map ----------
@app.route("/map")
def live_map():
    return render_template("map.html", speeds=TRIP_SPEEDS,
                           selected=request.args.get("bus", ""))


@app.route("/api/live")
def api_live():
    try:
        return jsonify(service.live_data())
    except BiyaheroError as err:
        return jsonify(error=str(err)), 500


@app.route("/api/admin/buses/<bus_id>/<action>", methods=["POST"])
def api_bus_action(bus_id, action):
    if not session.get("is_admin"):
        return jsonify(error="Admin only."), 403
    data = request.get_json(silent=True) or {}
    try:
        if action == "start":
            service.start_trip(bus_id, data.get("speed"))
        elif action == "end":
            service.end_trip(bus_id)
        elif action == "move":
            service.move_bus(bus_id, data.get("latitude"),
                             data.get("longitude"))
        else:
            abort(404)
    except BiyaheroError as err:
        return jsonify(error=str(err)), 400
    return jsonify(ok=True)


# ---------- admin: buses ----------
@app.route("/admin/buses/add", methods=["GET", "POST"])
@admin_required
def add_bus():
    form = request.form
    if request.method == "POST":
        try:
            stop_ids = _form_stop_ids(form)
            start = service.validate_stop_points(stop_ids)[0]
            route = service.build_route(stop_ids[0], stop_ids[-1])
            # a new bus starts at the first stop of its route
            bus = service.add_bus(form.get("bus_id"), form.get("name"), route,
                            form.get("latitude") or start.latitude,
                            form.get("longitude") or start.longitude,
                            form.get("capacity"))
            service.set_route(bus.bus_id, stop_ids)
            flash("Bus added!", "success")
            return redirect(url_for("home"))
        except BiyaheroError as err:
            flash(str(err), "error")
    return render_template("bus_form.html", bus=form, editing=False,
                           stops=_stop_choices(),
                           route_from=form.get("route_from", ""),
                           route_to=form.get("route_to", ""),
                           route_via=form.getlist("route_via"))


@app.route("/admin/buses/<bus_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_bus(bus_id):
    try:
        bus = service.get_bus(bus_id)
    except BiyaheroError as err:
        flash(str(err), "error")
        return redirect(url_for("home"))

    if request.method == "POST":
        form = request.form
        try:
            stop_ids = _form_stop_ids(form)
            points = service.validate_stop_points(stop_ids)
            route = service.build_route(stop_ids[0], stop_ids[-1])
            old_ids = [s.stop_id for s in service.stop_points(bus_id)]
            service.update_bus(bus_id, name=form.get("name"),
                               route=route,
                               latitude=form.get("latitude"),
                               longitude=form.get("longitude"),
                               capacity=form.get("capacity"))
            # saving the same stops again must not reset a running trip
            if [s.stop_id for s in points] != old_ids:
                service.set_route(bus_id, stop_ids)
            flash("Bus updated!", "success")
            return redirect(url_for("home"))
        except BiyaheroError as err:
            flash(str(err), "error")
        route_from = form.get("route_from", "")
        route_to = form.get("route_to", "")
        route_via = form.getlist("route_via")
    else:
        ids = [s.stop_id for s in service.stop_points(bus.bus_id)]
        route_from = ids[0] if ids else ""             # preselect current route
        route_to = ids[-1] if ids else ""
        route_via = ids[1:-1]
    return render_template("bus_form.html", bus=bus, editing=True,
                           stops=_stop_choices(),
                           route_from=route_from, route_to=route_to,
                           route_via=route_via)


@app.route("/admin/buses/<bus_id>/delete", methods=["POST"])
@admin_required
def delete_bus(bus_id):
    try:
        service.delete_bus(bus_id)
        flash("Bus deleted.", "success")
    except BiyaheroError as err:
        flash(str(err), "error")
    return redirect(url_for("home"))


# ---------- admin: stops ----------
@app.route("/admin/stops/add", methods=["GET", "POST"])
@admin_required
def add_stop():
    form = request.form
    if request.method == "POST":
        try:
            service.add_stop(form.get("stop_id"), form.get("name"),
                             form.get("latitude"), form.get("longitude"))
            flash("Stop added!", "success")
            return redirect(url_for("stops"))
        except BiyaheroError as err:
            flash(str(err), "error")
    return render_template("stop_form.html", stop=form, editing=False)


@app.route("/admin/stops/<stop_id>/edit", methods=["GET", "POST"])
@admin_required
def edit_stop(stop_id):
    try:
        stop = service.get_stop(stop_id)
    except BiyaheroError as err:
        flash(str(err), "error")
        return redirect(url_for("stops"))

    if request.method == "POST":
        form = request.form
        try:
            service.update_stop(stop_id, name=form.get("name"),
                                latitude=form.get("latitude"),
                                longitude=form.get("longitude"))
            flash("Stop updated!", "success")
            return redirect(url_for("stops"))
        except BiyaheroError as err:
            flash(str(err), "error")
    return render_template("stop_form.html", stop=stop, editing=True)


@app.route("/admin/stops/<stop_id>/delete", methods=["POST"])
@admin_required
def delete_stop(stop_id):
    try:
        service.delete_stop(stop_id)
        flash("Stop deleted.", "success")
    except BiyaheroError as err:
        flash(str(err), "error")
    return redirect(url_for("stops"))


if __name__ == "__main__":
    app.run(debug=True)