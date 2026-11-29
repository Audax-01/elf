import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta
from urllib.parse import urlencode

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader
from starlette.exceptions import HTTPException
from starlette.middleware.sessions import SessionMiddleware

from config import (
    ARTISTS,
    BASE_DIR,
    CARD_RE,
    CVC_RE,
    DATA_DIR,
    EMAIL_RE,
    EXHIBITIONS,
    EXPIRY_RE,
    FACILITIES,
    FAQ,
    MUSEUM,
    OPENING_HOURS,
    UTC,
)
from database import (
    BookingError,
    authenticate,
    book_tickets,
    bookings_between,
    cancel_booking,
    close_slot,
    create_user,
    db,
    get_booking,
    get_ticket_types,
    get_user,
    init_db,
    is_admin,
    reopen_slot,
    slot_availability,
)
from museum import (
    add_days,
    barcode_bars,
    business_date,
    format_euro,
    format_long_date,
    format_price,
    is_valid_date_key,
    parse_instant,
    slot_date_key,
    slot_time,
)


def load_secret():
    secret = os.environ.get("SECRET_KEY")
    if secret:
        return secret
    path = DATA_DIR / "secret_key"
    if not path.exists():
        path.write_text(secrets.token_hex(32))
        path.chmod(0o600)
    return path.read_text().strip()


init_db()
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
app.add_middleware(
    SessionMiddleware,
    secret_key=load_secret(),
    session_cookie="artpass",
    max_age=60 * 60 * 24 * 14,
    same_site="lax",
)

ROUTES = {
    "home": "/",
    "tickets": "/tickets",
    "visit": "/visit",
    "auth": "/auth",
    "logout": "/auth/logout",
    "admin": "/admin",
    "admin_slot": "/admin/slot",
    "admin_cancel": "/admin/cancel",
    "admin_walk_in": "/admin/walk-in",
}


templates = Environment(loader=FileSystemLoader(BASE_DIR / "templates"), autoescape=True)


def url_for(name, **params):
    if name == "static":
        return "/static/" + params["filename"]
    url = ROUTES[name]
    return f"{url}?{urlencode(params)}" if params else url


def csrf_token(request):
    if "csrf" not in request.session:
        request.session["csrf"] = secrets.token_urlsafe(24)
    return request.session["csrf"]


async def check_csrf(request):
    sent = request.headers.get("x-csrf-token")
    if not sent:
        sent = (await request.form()).get("csrf_token")
    expected = request.session.get("csrf", "")
    if not sent or not expected or not secrets.compare_digest(str(sent), expected):
        raise HTTPException(400, "Your session expired. Please reload the page and try again.")


def flash(request, message, kind="success"):
    request.session.setdefault("flashes", []).append([kind, message])


def render(request, name, status=200, **context):
    context.update(
        request=request,
        flashes=request.session.pop("flashes", []),
        csrf_token=lambda: csrf_token(request),
        current_year=datetime.now(UTC).year,
    )
    return HTMLResponse(templates.get_template(name).render(**context), status_code=status)


def redirect(url):
    return RedirectResponse(url, status_code=303)


def current_user(request, conn):
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    user = get_user(conn, user_id)
    if user is None:
        request.session.pop("user_id", None)
    return user


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    return response


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"ok": False, "error": exc.detail}, status_code=exc.status_code)
    if exc.status_code == 404:
        return render(request, "404.html", status=404)
    return render(request, "error.html", status=exc.status_code, message=exc.detail, code=exc.status_code)


@app.get("/")
async def home(request: Request):
    with db() as conn:
        types = get_ticket_types(conn)
    return render(request, "index.html", ticket_types=types, artists=ARTISTS, exhibitions=EXHIBITIONS)


@app.get("/visit")
async def visit(request: Request):
    with db() as conn:
        types = get_ticket_types(conn)
    return render(request, "visit.html", ticket_types=types, facilities=FACILITIES, faq=FAQ)


@app.get("/tickets")
async def tickets(request: Request):
    with db() as conn:
        types = get_ticket_types(conn)
    return render(request, "tickets.html", ticket_types=types, today=business_date())


@app.get("/booking/{code}")
async def booking_page(request: Request, code: str):
    with db() as conn:
        row = get_booking(conn, code)
        types = get_ticket_types(conn)
    if row is None:
        return render(request, "booking_not_found.html", status=404)
    lines = [
        {"name": t["name"], "qty": row["tickets"][t["code"]]}
        for t in types
        if row["tickets"].get(t["code"], 0) > 0
    ]
    return render(request, "booking.html", booking=row, lines=lines, bars=barcode_bars(row["code"]))


@app.get("/api/availability")
async def availability(request: Request):
    key = request.query_params.get("date", "")
    if not is_valid_date_key(key):
        return JSONResponse({"error": "Could not load available times"}, status_code=400)
    with db() as conn:
        return JSONResponse(slot_availability(conn, key))


@app.post("/api/bookings")
async def create_booking(request: Request):
    await check_csrf(request)
    try:
        data = await request.json()
    except ValueError:
        data = None
    if not isinstance(data, dict) or not isinstance(data.get("tickets"), dict):
        return JSONResponse({"ok": False, "error": "Choose at least one ticket."}, status_code=400)

    with db() as conn:
        types = get_ticket_types(conn)
        try:
            qty = {t["code"]: int(data["tickets"].get(t["code"], 0) or 0) for t in types}
        except (TypeError, ValueError):
            return JSONResponse({"ok": False, "error": "Invalid ticket quantity."}, status_code=400)
        cents = sum(qty[t["code"]] * t["price_cents"] for t in types)

        # checkout is a practice form: the card is checked for shape and never stored
        if cents > 0:
            card = data.get("card") if isinstance(data.get("card"), dict) else {}
            number = re.sub(r"\D", "", str(card.get("number", "")))
            problem = None
            if len(str(card.get("holder", "")).strip()) < 2:
                problem = "Please enter the name on the card."
            elif not CARD_RE.match(number):
                problem = "Please enter a full card number."
            elif not EXPIRY_RE.match(str(card.get("expiry", ""))):
                problem = "Expiry should look like MM/YY."
            elif not CVC_RE.match(str(card.get("cvc", ""))):
                problem = "Please enter the 3 or 4 digit security code."
            if problem:
                return JSONResponse({"ok": False, "error": problem})

        try:
            code = book_tickets(
                conn,
                slot=str(data.get("slotStart", "")),
                name=str(data.get("name", "")),
                email=str(data.get("email", "")),
                phone=str(data.get("phone", "") or ""),
                tickets=qty,
            )
        except BookingError as exc:
            return JSONResponse({"ok": False, "error": str(exc)})
    return JSONResponse({"ok": True, "code": code, "url": f"/booking/{code}"})


@app.get("/auth")
async def auth_page(request: Request):
    with db() as conn:
        if current_user(request, conn):
            return redirect("/admin")
    mode = "signup" if request.query_params.get("mode") == "signup" else "signin"
    return render(request, "auth.html", mode=mode)


@app.post("/auth")
async def auth_submit(request: Request):
    await check_csrf(request)
    mode = "signup" if request.query_params.get("mode") == "signup" else "signin"
    form = await request.form()
    email = str(form.get("email", "")).strip()
    password = str(form.get("password", ""))

    error = None
    with db() as conn:
        if not email or len(password) < 6:
            error = "Enter your email and a password of at least 6 characters."
        elif mode == "signin":
            user = authenticate(conn, email, password)
            if user:
                request.session.clear()
                request.session["user_id"] = user["id"]
                return redirect("/admin")
            error = "Invalid email or password."
        elif not EMAIL_RE.match(email):
            error = "Please enter a valid email address."
        else:
            try:
                user_id = create_user(conn, email, password)
            except sqlite3.IntegrityError:
                error = "An account with this email already exists."
            else:
                request.session.clear()
                request.session["user_id"] = user_id
                return redirect("/admin")

    flash(request, error, "error")
    return render(request, "auth.html", mode=mode)


@app.post("/auth/logout")
async def logout(request: Request):
    await check_csrf(request)
    request.session.clear()
    return redirect("/")


def staff_only(request, conn):
    """Return the signed-in staff user, or raise 401/403."""
    user = current_user(request, conn)
    if not user:
        raise HTTPException(401, "Please sign in first.")
    if not is_admin(conn, user["id"]):
        raise HTTPException(403, "This account isn't museum staff.")
    return user


@app.get("/admin")
async def admin(request: Request):
    with db() as conn:
        user = current_user(request, conn)
        if not user:
            return redirect("/auth")
        if not is_admin(conn, user["id"]):
            return render(request, "admin_denied.html", user=user)

        key = request.query_params.get("date", "")
        if not is_valid_date_key(key):
            key = business_date()

        types = get_ticket_types(conn)
        slots = slot_availability(conn, key)
        rows = bookings_between(conn, slots[0]["slot_start"], slots[-1]["slot_start"]) if slots else []

    confirmed = [b for b in rows if b["status"] == "confirmed"]
    stats = {
        "count": len(confirmed),
        "visitors": sum(b["ticket_count"] for b in confirmed),
        "revenue": sum(b["total_cents"] for b in confirmed),
        "capacity": len(slots) * MUSEUM["capacity_per_slot"],
    }
    now = datetime.now(UTC)
    walk_in_slots = [
        s
        for s in slots
        if not s["blocked"] and s["remaining"] > 0 and parse_instant(s["slot_start"]) + timedelta(hours=1) > now
    ]
    for b in rows:
        b["summary"] = ", ".join(
            f"{b['tickets'][t['code']]} {t['name']}" for t in types if b["tickets"].get(t["code"], 0) > 0
        )
    return render(
        request,
        "admin.html",
        user=user,
        date=key,
        prev_date=add_days(key, -1),
        next_date=add_days(key, 1),
        today=business_date(),
        types=types,
        slots=slots,
        bookings=rows,
        stats=stats,
        walk_in_slots=walk_in_slots,
    )


def back_to_day(form):
    key = str(form.get("date", ""))
    return redirect(url_for("admin", date=key if is_valid_date_key(key) else business_date()))


@app.post("/admin/slot")
async def admin_slot(request: Request):
    await check_csrf(request)
    form = await request.form()
    with db() as conn:
        staff_only(request, conn)
        slot = str(form.get("slot", ""))
        try:
            if form.get("action") == "reopen":
                reopen_slot(conn, slot)
                flash(request, "Entry time reopened")
            else:
                close_slot(conn, slot)
                flash(request, "Entry time closed to new bookings")
        except (ValueError, BookingError):
            flash(request, "Couldn't update that time. Please try again.", "error")
    return back_to_day(form)


@app.post("/admin/cancel")
async def admin_cancel(request: Request):
    await check_csrf(request)
    form = await request.form()
    with db() as conn:
        staff_only(request, conn)
        try:
            booking_id = int(form.get("booking_id", ""))
        except ValueError:
            raise HTTPException(400, "Invalid booking.")
        if cancel_booking(conn, booking_id):
            flash(request, "Booking cancelled, places released")
        else:
            flash(request, "Couldn't cancel this booking.", "error")
    return back_to_day(form)


@app.post("/admin/walk-in")
async def admin_walk_in(request: Request):
    await check_csrf(request)
    form = await request.form()
    with db() as conn:
        staff_only(request, conn)
        qty = {}
        for t in get_ticket_types(conn):
            try:
                qty[t["code"]] = int(form.get(f"qty_{t['code']}", "0") or 0)
            except ValueError:
                qty[t["code"]] = 0
        try:
            code = book_tickets(
                conn,
                slot=str(form.get("slot", "")),
                name=str(form.get("name", "")),
                email="",
                phone="",
                tickets=qty,
                source="walk_in",
                staff=True,
            )
            flash(request, f"Walk-in added · {code}")
        except BookingError as exc:
            flash(request, str(exc), "error")
    return back_to_day(form)


templates.globals.update(
    MUSEUM=MUSEUM,
    OPENING_HOURS=OPENING_HOURS,
    url_for=url_for,
    format_euro=format_euro,
    format_price=format_price,
    format_long_date=format_long_date,
    slot_time=slot_time,
    slot_date_key=slot_date_key,
)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", 8000)))
