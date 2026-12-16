"""Pure text-formatting helpers (no input, no state changes)."""

from .models import BOOKED, CONFIRMED, Booking


def format_table(headers, rows) -> str:
    """Left-aligned text table with a header rule."""
    table = [[str(cell) for cell in row] for row in rows]
    widths = [len(h) for h in headers]
    for row in table:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))
    line = "  ".join(h.ljust(widths[i]) for i, h in enumerate(headers)).rstrip()
    rule = "  ".join("-" * w for w in widths)
    body = ["  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)).rstrip()
            for row in table]
    return "\n".join([line, rule] + body)


def format_seat_map(seats, per_row=5) -> str:
    """Grid of seats: the number when free, XX when booked."""
    lines = []
    for start in range(0, len(seats), per_row):
        cells = []
        for seat in seats[start:start + per_row]:
            cells.append("XX" if seat.status == BOOKED else f"{seat.number:02d}")
        lines.append("   ".join(f"[{cell}]" for cell in cells))
    legend = "Legend: [01] = available seat number, [XX] = booked"
    return "\n".join(lines + ["", legend])


def format_booking(booking: Booking) -> str:
    if booking.status == CONFIRMED:
        seat = str(booking.seat_no)
    elif booking.seat_no is not None:
        seat = f"{booking.seat_no} (released)"
    else:
        seat = "- (not assigned)"
    rows = [
        ("Booking ID", booking.booking_id),
        ("Customer", booking.name),
        ("Contact", booking.contact),
        ("Seat number", seat),
        ("Status", booking.status),
        ("Priority", booking.priority),
        ("Created", booking.created_at),
        ("Last updated", booking.updated_at),
    ]
    return "\n".join(f"  {label:<13}: {value}" for label, value in rows)


def format_bookings_table(bookings) -> str:
    rows = [(b.booking_id, b.name, b.contact,
             b.seat_no if b.seat_no is not None else "-", b.status, b.priority)
            for b in bookings]
    return format_table(["Booking ID", "Customer", "Contact", "Seat", "Status", "Priority"], rows)


def format_history(records) -> str:
    rows = [(r.record_id, r.timestamp, r.action, r.booking_id, r.name,
             r.seat_no if r.seat_no is not None else "-", r.note) for r in records]
    return format_table(["#", "Time", "Action", "Booking ID", "Customer", "Seat", "Note"], rows)


def format_waiting_list(waiting: dict) -> str:
    priority, normal, nxt = waiting["priority"], waiting["normal"], waiting["next"]
    if not priority and not normal:
        return "The waiting list is empty."
    parts = []
    if priority:
        rows = [(i, b.booking_id, b.name, b.priority) for i, b in enumerate(priority, 1)]
        parts.append("Priority list (VIP before SENIOR, then first-come-first-served):")
        parts.append(format_table(["Pos", "Booking ID", "Customer", "Priority"], rows))
    if normal:
        rows = [(i, b.booking_id, b.name) for i, b in enumerate(normal, 1)]
        parts.append("Normal queue (first-come-first-served):")
        parts.append(format_table(["Pos", "Booking ID", "Customer"], rows))
    if nxt is not None:
        parts.append(f"Next to receive a released seat: {nxt.booking_id} ({nxt.name}, {nxt.priority})")
    return "\n\n".join(parts)


def format_statistics(stats: dict) -> str:
    rows = [
        ("Total seats", stats["total_seats"]),
        ("Available seats", stats["available_seats"]),
        ("Booked seats", stats["booked_seats"]),
        ("Confirmed bookings", stats["confirmed_bookings"]),
        ("Cancellations", stats["cancellations"]),
        ("Waiting-list size", stats["waiting_list_size"]),
        ("  - priority (VIP/SENIOR)", stats["priority_waiting"]),
        ("  - normal", stats["normal_waiting"]),
        ("Total booking requests", stats["total_requests"]),
    ]
    return "\n".join(f"  {label:<26}: {value}" for label, value in rows)
