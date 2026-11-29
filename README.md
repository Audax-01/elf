# ArtPass Booking

A timed-entry ticket booking site for a small Paris art museum, Galerie Lumière. Visitors pick a day and an entry time, choose tickets and get an e-ticket with a booking code. Museum staff have a dashboard to manage the day.

Built with FastAPI, Jinja2 templates and SQLite.

## Features

- Booking in five steps: day, entry time, tickets, details, payment
- Hourly entry slots (10:00 to 17:00, Paris time), 40 visitors per slot, closed on Mondays
- Up to 20 tickets per booking, bookable up to 60 days ahead
- Children under 12 must book with an adult ticket
- Practice checkout: card details are checked for format only and never stored
- Printable e-ticket with booking code and barcode
- Staff dashboard: daily bookings, walk-ins, closing and reopening entry times, cancellations
- The first account created becomes the admin

## Run it

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

Then open http://127.0.0.1:8000.

To create the admin account, go to `/auth`, choose "Create an account" and sign up. The first account gets staff access.

Set a `SECRET_KEY` environment variable for anything beyond local use. Without it, a key is generated and saved in `data/`.

## Project layout

```
main.py          routes, sessions, CSRF
config.py        museum details, page content, settings
museum.py        date, slot and price helpers
database.py      SQLite schema and booking rules
templates/       Jinja2 pages
static/          css, js and images
```

## Credits

Based on [Audax-01/artpass-booking](https://github.com/Audax-01/artpass-booking). Artwork images come from that project.
