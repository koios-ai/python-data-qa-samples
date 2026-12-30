"""Generate the synthetic October 2026 exports used by this sample.

Run:  python make_sample_data.py            (writes data/)
      python make_sample_data.py --out DIR  (writes somewhere else)

The random seed is fixed, so every run produces the same rows. All names are
invented and every e-mail address uses example.com.
"""

from __future__ import annotations

import argparse
import csv
import random
from datetime import datetime, timedelta
from pathlib import Path

from openpyxl import Workbook

SEED = 2026
FIRST = "Anna Ben Clara David Emma Felix Greta Hannah Jonas Lea Lukas Mia Noah Paula Sophie Tim"
LAST = "Becker Fischer Hoffmann Keller Lang Meyer Neumann Richter Schulz Vogel Wagner Weber Krüger"
CITIES = ["Berlin", "Hamburg", "Köln", "Leipzig", "Dresden", "Bremen", "Mainz", "Kiel"]
FIXED_TIME = datetime(2026, 11, 1, 8, 0, 0)  # workbook metadata, keeps files stable

# Order numbers with a deliberate problem (see README "Results").
OVERPAID_TWICE = 1077  # customer paid the full amount twice
REFUNDED = 1103  # paid, then fully refunded
PARTIAL = (1058, 1164)  # customer paid only part of the total
CENTS_OFF = 1131  # payment is EUR 0.03 short
NOT_IN_CRM = 1190  # customer e-mail missing from the CRM
SPECIAL = {OVERPAID_TWICE, REFUNDED, CENTS_OFF, NOT_IN_CRM, *PARTIAL}

Order = tuple[int, datetime, int, str]  # number, placed, cents, e-mail


def messy_email(rng: random.Random, email: str) -> str:
    """Return the e-mail with random upper case and stray spaces."""
    choice = rng.random()
    if choice < 0.3:
        email = email.title()
    elif choice < 0.4:
        email = email.upper()
    if rng.random() < 0.3:
        email = rng.choice([" ", "  "]) + email + rng.choice(["", " "])
    return email


def money(cents: int) -> str:
    return f"{cents / 100:.2f}"


def save(wb: Workbook, path: Path) -> None:
    wb.properties.created = FIXED_TIME
    wb.properties.modified = FIXED_TIME
    wb.properties.creator = "make_sample_data.py"
    wb.save(path)


def build(out: Path) -> None:
    rng = random.Random(SEED)  # nosec B311 # deterministic synthetic sample fixture
    out.mkdir(parents=True, exist_ok=True)

    # --- customers.xlsx: 143 people; 5 entered twice, 1 entered three times.
    people = []
    for first in FIRST.split():
        for last in LAST.split():
            people.append((first, last))
    rng.shuffle(people)
    people = people[:143]
    customers = []
    for n, (first, last) in enumerate(people, start=1):
        login = f"{first}.{last.replace('ü', 'ue')}{n}".lower()
        customers.append([f"{first} {last}", f"{login}@example.com", rng.choice(CITIES)])
    rows: list[list[str | None]] = [[name, messy_email(rng, email), city] for name, email, city in customers]
    for k, index in enumerate(rng.sample(range(143), 6)):  # added again later in the CRM
        name, email, city = customers[index]
        for _ in range(2 if k == 0 else 1):
            rows.append([name.lower(), "  " + email.upper(), rng.choice([city, None])])
    wb = Workbook()
    ws = wb.worksheets[0]
    ws.title = "Customers"
    ws.append(["Customer ID", "Name", "E-Mail", "City"])
    for n, row in enumerate(rows, start=1):
        ws.append([f"C-{n:04d}", *row])
    save(wb, out / "customers.xlsx")

    # --- orders.xlsx: 200 orders in October 2026.
    start = datetime(2026, 10, 1, 9, 0)
    orders: list[Order] = []
    for number in range(1001, 1201):
        placed = start + timedelta(minutes=rng.randrange(0, 30 * 24 * 60))
        cents = rng.randrange(9, 250) * 100 + rng.choice([0, 50, 90, 99])
        email = rng.choice(customers)[1]
        if number == NOT_IN_CRM:
            email = "new.customer@example.com"
        orders.append((number, placed, cents, messy_email(rng, email)))
    wb = Workbook()
    ws = wb.worksheets[0]
    ws.title = "Orders"
    ws.append(["Order No", "Order Date", "Customer Email", "Total EUR"])
    for number, placed, cents, email in orders:
        style = rng.random()
        order_id = number if style < 0.1 else f"SO-{number}"
        when: datetime | str
        if style < 0.6:
            when = placed
        elif style < 0.85:
            when = placed.strftime("%Y-%m-%d")
        else:
            when = placed.strftime("%d.%m.%Y")
        total = money(cents).replace(".", ",") if rng.random() < 0.03 else cents / 100
        ws.append([order_id, when, email, total])
    for (cell,) in ws.iter_rows(min_row=2, min_col=2, max_col=2):
        if isinstance(cell.value, datetime):
            cell.number_format = "DD.MM.YYYY HH:MM"
    save(wb, out / "orders.xlsx")

    # --- payments.csv: one row per payment or refund.
    plain = [o for o in orders if o[0] not in SPECIAL]
    rng.shuffle(plain)
    unpaid, split = plain[:8], plain[8:20]
    payments: list[tuple[datetime, str, int, str]] = []

    def pay(
        order: Order,
        cents: int,
        kind: str = "payment",
        ref: str | None = None,
        days: int | None = None,
    ) -> None:
        number, placed, _, _ = order
        ref = ref or rng.choice(["#{}", "{}", "SO-{}", "Order {}", "so-0{}"]).format(number)
        when = placed + timedelta(hours=rng.randrange(1, 72) if days is None else days * 24)
        payments.append((when, ref, cents, kind))

    for order in orders:
        number, _, cents, _ = order
        if order in unpaid:
            continue
        if order in split:  # instalment: two payments that add up exactly
            half = cents // 2
            pay(order, half)
            pay(order, cents - half, days=14)
        elif number == OVERPAID_TWICE:
            pay(order, cents)
            pay(order, cents)
        elif number == REFUNDED:
            pay(order, cents)
            pay(order, -cents, kind="refund", days=10)
        elif number in PARTIAL:
            pay(order, cents * 6 // 10)
        elif number == CENTS_OFF:
            pay(order, cents - 3)
        else:
            pay(order, cents)
    pay(orders[40], 4990, ref="#1250")  # no such order
    pay(orders[90], 2500, ref="SO-0999")  # no such order
    pay(orders[120], 7900, ref="INV-7781")  # an invoice number, not an order number
    payments.sort(key=lambda p: p[0])

    lines = []
    for n, (paid_at, ref, cents, kind) in enumerate(payments):
        when_text = paid_at.strftime("%d/%m/%Y" if n % 3 == 0 else "%Y-%m-%dT%H:%M:%S")
        lines.append([f"TX-{700001 + n}", when_text, ref, money(cents), "EUR", kind])
    lines.insert(150, list(lines[149]))  # the provider exported one row twice
    with open(out / "payments.csv", "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["transaction_id", "date", "reference", "amount", "currency", "type"])
        writer.writerows(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=Path(__file__).parent / "data")
    build(parser.parse_args().out)
