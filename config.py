import os
import re
from datetime import timezone
from pathlib import Path
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("ARTPASS_DATA", BASE_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "artpass.db"

MUSEUM = {
    "name": "Galerie Lumière",
    "short": "Lumière",
    "time_zone": "Europe/Paris",
    "address_lines": ["14 Rue de la Lumière", "75003 Paris, France"],
    "email": "visit@galerielumiere.fr",
    "phone": "+33 1 42 00 18 18",
    "capacity_per_slot": 40,
    "max_tickets_per_booking": 20,
    "max_days_ahead": 60,
    "first_entry_hour": 10,
    "last_entry_hour": 17,
}

OPENING_HOURS = [
    {"days": "Monday", "hours": "Closed"},
    {"days": "Tuesday – Sunday", "hours": "10:00 – 18:00"},
    {"days": "Last entry", "hours": "17:00"},
]

PARIS = ZoneInfo(MUSEUM["time_zone"])
UTC = timezone.utc
SLOT_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CARD_RE = re.compile(r"^\d{13,19}$")
EXPIRY_RE = re.compile(r"^(0[1-9]|1[0-2])/\d{2}$")
CVC_RE = re.compile(r"^\d{3,4}$")

ARTISTS = [
    [
        {"parts": [("Van Gogh", "")], "works": 5},
        {"parts": [("Gustav Klimt", "")], "works": 12},
        {"parts": [("Joan ", ""), ("Miró", "script")], "works": 9},
    ],
    [
        {"parts": [("Salvador Dalí", "")], "works": 8},
        {"parts": [("Edgar Degas", "")], "works": 11, "highlight": True},
        {"parts": [("Jan Vermeer", "")], "works": 10},
    ],
    [
        {"parts": [("Claude Monet", "")], "works": 13},
        {"parts": [("Rembrandt ", ""), ("van", "italic"), (" Rijn", "")], "works": 4},
    ],
]

EXHIBITIONS = [
    {
        "title": "The Golden Embrace",
        "artist": "Vienna Secession",
        "dates": "Until 15 March",
        "room": "East Wing · Room 4",
        "image": "img/art-gold.jpg",
        "alt": "Painting of an embracing couple wrapped in an ornate golden robe",
    },
    {
        "title": "Letters by the Window",
        "artist": "Dutch Golden Age",
        "dates": "Until 28 February",
        "room": "North Gallery · Room 2",
        "image": "img/art-letter.jpg",
        "alt": "Painting of a young woman in a blue and yellow headscarf reading a letter",
    },
    {
        "title": "Water & Light",
        "artist": "Impressionism",
        "dates": "Permanent collection",
        "room": "Garden Hall",
        "image": "img/art-waterlilies.jpg",
        "alt": "Impressionist painting of water lilies on a pond at dusk",
    },
]

FACILITIES = [
    {"icon": "accessibility", "title": "Step-free access", "text": "Lifts to every floor and wheelchairs to borrow at the cloakroom."},
    {"icon": "baby", "title": "Families", "text": "Pram parking, baby changing rooms and a children's drawing trail."},
    {"icon": "coffee", "title": "Café Lumière", "text": "Coffee, pastries and lunch in the glass courtyard, 10:00 – 17:30."},
    {"icon": "shopping-bag", "title": "Shop", "text": "Prints, books and gifts. Open to everyone, no ticket needed."},
    {"icon": "camera", "title": "Photography", "text": "Allowed without flash or tripods, except where signs say otherwise."},
    {"icon": "clock", "title": "How long", "text": "Most visitors stay 1.5 to 2 hours. You may stay until closing."},
]

FAQ = [
    {
        "q": "Do I need to book in advance?",
        "a": "We recommend it. Each entry hour welcomes up to 40 visitors, and weekends often sell out. Any remaining places are sold at the desk.",
    },
    {
        "q": "Can I arrive late for my entry time?",
        "a": "Yes, you can enter any time during your booked hour. If you miss the hour, our desk will do its best to fit you into a later one.",
    },
    {
        "q": "Do children need a ticket?",
        "a": "Children under 12 enter free but still need a ticket so we can keep the rooms comfortable. They must come with an adult.",
    },
    {
        "q": "How do I show my ticket?",
        "a": "Show your booking code on your phone or a printout at the entrance. You'll find it on the confirmation page after booking.",
    },
    {
        "q": "Can I change or cancel my booking?",
        "a": f"Email {MUSEUM['email']} with your booking code at least 24 hours before your visit and we'll help.",
    },
    {
        "q": "Are bags allowed?",
        "a": "Small bags are fine. Backpacks, large bags and umbrellas go in the free cloakroom.",
    },
]
