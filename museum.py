from datetime import date, datetime, timedelta

from config import MUSEUM, PARIS, SLOT_FORMAT, UTC


def format_euro(cents):
    euros, rem = divmod(int(cents), 100)
    return f"€{euros:,}" if rem == 0 else f"€{euros:,}.{rem:02d}"


def format_price(cents):
    return "Free" if cents == 0 else format_euro(cents)


def business_date(instant=None):
    instant = instant or datetime.now(UTC)
    return instant.astimezone(PARIS).date().isoformat()


def key_to_date(key):
    return date.fromisoformat(key)


def add_days(key, days):
    return (key_to_date(key) + timedelta(days=days)).isoformat()


def is_valid_date_key(key):
    try:
        return date.fromisoformat(key).isoformat() == key
    except (TypeError, ValueError):
        return False


def format_long_date(key):
    d = key_to_date(key)
    return f"{d.strftime('%A')} {d.day} {d.strftime('%B %Y')}"


def parse_instant(value):
    value = value.strip()
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("timestamp needs a time zone")
    return dt.astimezone(UTC)


def to_slot_string(dt):
    return dt.astimezone(UTC).strftime(SLOT_FORMAT)


def slot_time(instant):
    dt = parse_instant(instant) if isinstance(instant, str) else instant
    return dt.astimezone(PARIS).strftime("%H:%M")


def slot_date_key(instant):
    return business_date(parse_instant(instant))


def slots_for_date(key):
    d = key_to_date(key)
    if d.weekday() == 0:
        return []
    return [
        to_slot_string(datetime(d.year, d.month, d.day, hour, tzinfo=PARIS))
        for hour in range(MUSEUM["first_entry_hour"], MUSEUM["last_entry_hour"] + 1)
    ]


def slot_is_valid(slot):
    local = slot.astimezone(PARIS)
    return (
        local.weekday() != 0
        and local.minute == 0
        and local.second == 0
        and MUSEUM["first_entry_hour"] <= local.hour <= MUSEUM["last_entry_hour"]
    )


def barcode_bars(value):
    # purely decorative, derived from the booking code
    widths = []
    for i, ch in enumerate(value * 3):
        c = ord(ch) + i
        widths += [1 + (c % 3), 1 + ((c >> 2) % 2)]
    return [{"width": w * 2, "ink": i % 2 == 0} for i, w in enumerate(widths)]
