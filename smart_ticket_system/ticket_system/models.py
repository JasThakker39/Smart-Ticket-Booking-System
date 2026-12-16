"""Plain data classes and constants shared by every layer."""

from dataclasses import asdict, dataclass
from typing import Optional

# ---- Booking statuses -------------------------------------------------
CONFIRMED = "CONFIRMED"
WAITING = "WAITING"
CANCELLED = "CANCELLED"
BOOKING_STATUSES = (CONFIRMED, WAITING, CANCELLED)

# ---- Seat statuses ----------------------------------------------------
AVAILABLE = "AVAILABLE"
BOOKED = "BOOKED"

# ---- Customer priority ------------------------------------------------
# A lower level number is served first when a seat is released.
NORMAL = "NORMAL"
SENIOR = "SENIOR"
VIP = "VIP"
PRIORITY_LEVELS = {VIP: 1, SENIOR: 2, NORMAL: 3}

# ---- History actions --------------------------------------------------
ACTION_BOOKED = "BOOKED"          # seat confirmed immediately
ACTION_WAITLISTED = "WAITLISTED"  # added to the waiting list
ACTION_PROMOTED = "PROMOTED"      # moved from waiting list to a seat
ACTION_CANCELLED = "CANCELLED"    # booking cancelled by the customer
HISTORY_ACTIONS = (ACTION_BOOKED, ACTION_WAITLISTED, ACTION_PROMOTED, ACTION_CANCELLED)


@dataclass
class Seat:
    """One physical seat. ``booking_id`` is set only while it is BOOKED."""

    number: int
    status: str = AVAILABLE
    booking_id: Optional[str] = None


@dataclass
class Booking:
    """A booking request and its current state."""

    booking_id: str
    name: str
    contact: str
    seat_no: Optional[int]
    status: str
    priority: str
    created_at: str
    updated_at: str

    @property
    def number(self) -> int:
        """Numeric part of the ID (``BK00012`` -> 12); also the arrival order."""
        return int(self.booking_id[2:])

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class HistoryRecord:
    """One line of the audit trail (booking, waitlisting, promotion, cancellation)."""

    record_id: int
    action: str
    booking_id: str
    name: str
    contact: str
    seat_no: Optional[int]
    timestamp: str
    note: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CancelResult:
    """Outcome of a cancellation: the cancelled booking and who got the seat."""

    cancelled: Booking
    promoted: Optional[Booking] = None
