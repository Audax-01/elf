import hashlib
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta

from config import DB_PATH, EMAIL_RE, MUSEUM, UTC
from museum import parse_instant, slot_is_valid, slots_for_date, to_slot_string


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS user_roles (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role    TEXT NOT NULL CHECK (role IN ('admin', 'user')),
    PRIMARY KEY (user_id, role)
);

CREATE TABLE IF NOT EXISTS ticket_types (
    code        TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    price_cents INTEGER NOT NULL CHECK (price_cents >= 0),
    sort_order  INTEGER NOT NULL DEFAULT 0,
    active      INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS bookings (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    code           TEXT NOT NULL UNIQUE,
    slot_start     TEXT NOT NULL,
    visitor_name   TEXT NOT NULL,
    email          TEXT NOT NULL,
    phone          TEXT,
    tickets        TEXT NOT NULL DEFAULT '{}',
    ticket_count   INTEGER NOT NULL CHECK (ticket_count > 0),
    total_cents    INTEGER NOT NULL CHECK (total_cents >= 0),
    status         TEXT NOT NULL DEFAULT 'confirmed' CHECK (status IN ('confirmed', 'cancelled')),
    payment_status TEXT NOT NULL DEFAULT 'practice' CHECK (payment_status IN ('practice', 'paid', 'pay_at_desk')),
    source         TEXT NOT NULL DEFAULT 'online' CHECK (source IN ('online', 'walk_in')),
    created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE INDEX IF NOT EXISTS bookings_slot_idx ON bookings (slot_start) WHERE status = 'confirmed';

CREATE TABLE IF NOT EXISTS blocked_slots (
    slot_start TEXT PRIMARY KEY,
    reason     TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
"""

DEFAULT_TICKET_TYPES = [
    ("adult", "Adult", "Ages 18 to 64", 1800, 1),
    ("student", "Student", "With a valid student card", 1000, 2),
    ("senior", "Senior", "Ages 65 and over", 1200, 3),
    ("child", "Child", "Under 12, with an adult", 0, 4),
]


class BookingError(Exception):
    """Raised with a message that is safe to show to the visitor."""


@contextmanager
def db():
    conn = sqlite3.connect(DB_PATH, isolation_level=None, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
    finally:
        conn.close()


def init_db():
    with db() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        if conn.execute("SELECT COUNT(*) FROM ticket_types").fetchone()[0] == 0:
            conn.executemany(
                "INSERT INTO ticket_types (code, name, description, price_cents, sort_order) VALUES (?, ?, ?, ?, ?)",
                DEFAULT_TICKET_TYPES,
            )


def hash_password(password):
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt${salt.hex()}${digest.hex()}"


def check_password(password, stored):
    try:
        _, salt, digest = stored.split("$")
        new = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1)
    except ValueError:
        return False
    return secrets.compare_digest(new.hex(), digest)


def create_user(conn, email, password):
    # the first account to sign up becomes the admin
    conn.execute("BEGIN IMMEDIATE")
    try:
        cur = conn.execute(
            "INSERT INTO users (email, password_hash) VALUES (?, ?)",
            (email.strip().lower(), hash_password(password)),
        )
        if not conn.execute("SELECT 1 FROM user_roles WHERE role = 'admin' LIMIT 1").fetchone():
            conn.execute("INSERT INTO user_roles (user_id, role) VALUES (?, 'admin')", (cur.lastrowid,))
        conn.execute("COMMIT")
        return cur.lastrowid
    except Exception:
        conn.execute("ROLLBACK")
        raise


def authenticate(conn, email, password):
    row = conn.execute("SELECT * FROM users WHERE email = ?", (email.strip().lower(),)).fetchone()
    if row and check_password(password, row["password_hash"]):
        return row
    return None


def get_user(conn, user_id):
    return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def is_admin(conn, user_id):
    row = conn.execute("SELECT 1 FROM user_roles WHERE user_id = ? AND role = 'admin'", (user_id,)).fetchone()
    return row is not None


def get_ticket_types(conn):
    rows = conn.execute(
        "SELECT code, name, description, price_cents, sort_order FROM ticket_types WHERE active = 1 ORDER BY sort_order"
    ).fetchall()
    return [dict(r) for r in rows]


def slot_availability(conn, date_key):
    slots = slots_for_date(date_key)
    if not slots:
        return []
    marks = ",".join("?" for _ in slots)
    booked = {
        r["slot_start"]: r["n"]
        for r in conn.execute(
            f"SELECT slot_start, SUM(ticket_count) AS n FROM bookings "
            f"WHERE status = 'confirmed' AND slot_start IN ({marks}) GROUP BY slot_start",
            slots,
        )
    }
    blocked = {
        r["slot_start"]
        for r in conn.execute(f"SELECT slot_start FROM blocked_slots WHERE slot_start IN ({marks})", slots)
    }
    capacity = MUSEUM["capacity_per_slot"]
    result = []
    for s in slots:
        n = int(booked.get(s, 0))
        result.append(
            {
                "slot_start": s,
                "capacity": capacity,
                "booked": n,
                "remaining": max(capacity - n, 0),
                "blocked": s in blocked,
            }
        )
    return result


def book_tickets(conn, *, slot, name, email, phone, tickets, source="online", staff=False, now=None):
    now = now or datetime.now(UTC)

    if source not in ("online", "walk_in"):
        raise BookingError("Invalid booking source")
    if source == "walk_in" and not staff:
        raise BookingError("Only museum staff can add walk-in bookings")

    try:
        slot_dt = parse_instant(slot) if slot else None
    except ValueError:
        slot_dt = None
    if slot_dt is None or not slot_is_valid(slot_dt):
        raise BookingError("That is not an entry time. Please pick another time.")
    if source == "online" and slot_dt <= now:
        raise BookingError("This entry time has already passed.")
    if source == "walk_in" and slot_dt + timedelta(hours=1) <= now:
        raise BookingError("This entry time has already ended.")
    if slot_dt > now + timedelta(days=MUSEUM["max_days_ahead"]):
        raise BookingError(f"Bookings open {MUSEUM['max_days_ahead']} days ahead.")

    name = (name or "").strip()
    email = (email or "").strip()
    phone = (phone or "").strip()
    if not 2 <= len(name) <= 120:
        raise BookingError("Please enter your full name.")
    if source == "online" and (not EMAIL_RE.match(email) or len(email) > 200):
        raise BookingError("Please enter a valid email address.")
    if len(phone) > 40:
        raise BookingError("Phone number is too long.")

    limit = MUSEUM["max_tickets_per_booking"]
    chosen = {}
    count = 0
    total = 0
    for t in get_ticket_types(conn):
        try:
            qty = int(tickets.get(t["code"], 0) or 0)
        except (TypeError, ValueError):
            raise BookingError("Invalid ticket quantity.")
        if qty < 0 or qty > limit:
            raise BookingError("Invalid ticket quantity.")
        if qty:
            chosen[t["code"]] = qty
            count += qty
            total += qty * t["price_cents"]

    if count < 1:
        raise BookingError("Choose at least one ticket.")
    if count > limit:
        raise BookingError(f"A single booking can include up to {limit} tickets.")
    if source == "online" and set(chosen) == {"child"}:
        raise BookingError("Children under 12 must visit with an adult ticket holder.")

    slot_key = to_slot_string(slot_dt)

    # take the write lock before counting so two bookings can't both take the last places
    conn.execute("BEGIN IMMEDIATE")
    try:
        if conn.execute("SELECT 1 FROM blocked_slots WHERE slot_start = ?", (slot_key,)).fetchone():
            raise BookingError("This entry time is closed. Please pick another time.")

        booked = conn.execute(
            "SELECT COALESCE(SUM(ticket_count), 0) FROM bookings WHERE slot_start = ? AND status = 'confirmed'",
            (slot_key,),
        ).fetchone()[0]
        if booked + count > MUSEUM["capacity_per_slot"]:
            left = max(MUSEUM["capacity_per_slot"] - booked, 0)
            raise BookingError(f"Only {left} places left at this time.")

        while True:
            code = "GL-" + secrets.token_hex(3).upper()
            if not conn.execute("SELECT 1 FROM bookings WHERE code = ?", (code,)).fetchone():
                break

        conn.execute(
            "INSERT INTO bookings (code, slot_start, visitor_name, email, phone, tickets, ticket_count, "
            "total_cents, payment_status, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                code,
                slot_key,
                name,
                email.lower(),
                phone or None,
                json.dumps(chosen),
                count,
                total,
                "pay_at_desk" if source == "walk_in" else "practice",
                source,
            ),
        )
        conn.execute("COMMIT")
        return code
    except Exception:
        conn.execute("ROLLBACK")
        raise


def get_booking(conn, code):
    row = conn.execute(
        "SELECT code, slot_start, visitor_name, tickets, ticket_count, total_cents, status, payment_status "
        "FROM bookings WHERE code = ?",
        ((code or "").strip().upper(),),
    ).fetchone()
    if not row:
        return None
    booking = dict(row)
    booking["tickets"] = json.loads(booking["tickets"] or "{}")
    return booking


def bookings_between(conn, first, last):
    rows = conn.execute(
        "SELECT id, code, slot_start, visitor_name, email, phone, tickets, ticket_count, total_cents, "
        "status, payment_status, source FROM bookings WHERE slot_start >= ? AND slot_start <= ? "
        "ORDER BY slot_start, created_at",
        (first, last),
    ).fetchall()
    result = []
    for r in rows:
        b = dict(r)
        b["tickets"] = json.loads(b["tickets"] or "{}")
        result.append(b)
    return result


def close_slot(conn, slot):
    dt = parse_instant(slot)
    if not slot_is_valid(dt):
        raise BookingError("That is not an entry time.")
    conn.execute(
        "INSERT OR IGNORE INTO blocked_slots (slot_start, reason) VALUES (?, 'Closed by staff')",
        (to_slot_string(dt),),
    )


def reopen_slot(conn, slot):
    conn.execute("DELETE FROM blocked_slots WHERE slot_start = ?", (to_slot_string(parse_instant(slot)),))


def cancel_booking(conn, booking_id):
    cur = conn.execute(
        "UPDATE bookings SET status = 'cancelled' WHERE id = ? AND status = 'confirmed'", (booking_id,)
    )
    return cur.rowcount > 0
