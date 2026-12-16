"""Booking logic: seats, bookings, waiting lists, history, statistics, undo.

This module contains NO input()/print() and NO file access. The console
interface lives in ``cli.py`` / ``display.py`` and persistence in
``storage.py``; the manager only exposes ``to_dict`` / ``from_dict``.

Data structures at a glance
---------------------------
=========================  ===============================================
``_seats``  (list)         index = seat_no - 1  -> O(1) seat access
``_records`` (list)        every booking, ordered by booking number
``_index``  (dict)         booking_id -> Booking, O(1) average lookup
``_active_by_contact``     contact -> active bookings, O(1) duplicate check
``_normal_queue`` (Queue)  FIFO waiting list for NORMAL customers
``_priority_heap`` (heap)  waiting list for VIP / SENIOR customers
``_undo_stack`` (Stack)    one record per undoable operation
=========================  ===============================================

Waiting-list rules
------------------
* A request is waitlisted only when every seat is booked.
* NORMAL customers wait in a FIFO queue (first come, first served).
* VIP (level 1) and SENIOR (level 2) customers wait in a min-heap ordered
  by (level, arrival number): VIP before SENIOR, FIFO inside one level.
* When a seat is released the priority heap is served first, BUT after
  ``fairness_limit`` consecutive priority promotions, one NORMAL customer is
  served if any is waiting. This prevents starvation of the FIFO queue.
"""

import threading
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import wraps
from typing import Optional

from .algorithms import binary_search, linear_search, linear_search_all, merge_sort
from .data_structures import MinHeap, Queue, Stack
from .exceptions import (
    AlreadyCancelledError,
    BookingNotFoundError,
    DuplicateBookingError,
    NothingToUndoError,
    SeatUnavailableError,
    StorageError,
    TicketSystemError,
    ValidationError,
)
from .models import (
    ACTION_BOOKED,
    ACTION_CANCELLED,
    ACTION_PROMOTED,
    ACTION_WAITLISTED,
    AVAILABLE,
    BOOKED,
    BOOKING_STATUSES,
    CANCELLED,
    CONFIRMED,
    HISTORY_ACTIONS,
    NORMAL,
    PRIORITY_LEVELS,
    WAITING,
    Booking,
    CancelResult,
    HistoryRecord,
    Seat,
)
from .validators import (
    validate_booking_id,
    validate_contact,
    validate_name,
    validate_priority,
    validate_seat_count,
    validate_seat_number,
)

DEFAULT_SEATS = 20
DEFAULT_MAX_PER_CONTACT = 6  # seats one contact number may hold at once
MAX_SEATS = 10_000
DATA_VERSION = 1

# Kinds of undoable operation
_OP_BOOK_CONFIRMED = "BOOK_CONFIRMED"
_OP_BOOK_WAITLISTED = "BOOK_WAITLISTED"
_OP_CANCEL_CONFIRMED = "CANCEL_CONFIRMED"
_OP_CANCEL_WAITING = "CANCEL_WAITING"


@dataclass
class _UndoOp:
    """Everything needed to reverse one operation."""

    kind: str
    booking_id: str
    seat_no: Optional[int] = None
    promoted_id: Optional[str] = None
    prev_streak: int = 0
    history_events: int = 1  # history lines this operation appended
    prev_updated: dict = field(default_factory=dict)  # booking_id -> old updated_at
    group: list = field(default_factory=list)  # [(booking_id, seat_no)] for multi-seat bookings


def _synchronized(method):
    """Run a public method while holding the manager's lock."""

    @wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)

    return wrapper


def _default_clock() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _customer_matcher(query):
    """Return ``test(name, contact)`` for a customer search by name or phone number.

    Names match case-insensitively with spaces collapsed; a phone query may use
    spaces, dashes or a +91 prefix (same cleaning as ``validate_contact``).
    """
    wanted = " ".join(unicodedata.normalize("NFC", str(query)).split()).lower()
    digits = wanted.replace(" ", "").replace("-", "")
    if digits.startswith("+91"):
        digits = digits[3:]
    elif len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    return lambda name, contact: name.lower() == wanted or contact == digits


def _history_number(record: HistoryRecord) -> int:
    return int(record.booking_id[2:])


def _id_number(booking_id: str) -> int:
    return int(booking_id[2:])


class BookingManager:
    """All booking rules. Thread-safe: mutating calls are serialised by a lock."""

    def __init__(self, total_seats=DEFAULT_SEATS, max_active_per_contact=DEFAULT_MAX_PER_CONTACT,
                 fairness_limit=3, clock=None):
        if isinstance(total_seats, bool) or not isinstance(total_seats, int) \
                or not 1 <= total_seats <= MAX_SEATS:
            raise ValidationError(f"Total seats must be a whole number from 1 to {MAX_SEATS}.")
        if isinstance(max_active_per_contact, bool) or not isinstance(max_active_per_contact, int) \
                or max_active_per_contact < 1:
            raise ValidationError("max_active_per_contact must be at least 1.")
        if isinstance(fairness_limit, bool) or not isinstance(fairness_limit, int) \
                or fairness_limit < 1:
            raise ValidationError("fairness_limit must be at least 1.")

        self._lock = threading.RLock()
        self._clock = clock or _default_clock
        self._total_seats = total_seats
        self._max_active = max_active_per_contact
        self._fairness_limit = fairness_limit

        self._seats = [Seat(number=n) for n in range(1, total_seats + 1)]
        self._free_count = total_seats
        self._records = []                 # list of Booking, ascending booking number
        self._index = {}                   # booking_id -> Booking
        self._active_by_contact = {}       # contact -> number of CONFIRMED + WAITING
        self._normal_queue = Queue()       # booking_ids, FIFO
        self._priority_heap = MinHeap()    # (level, number, booking_id)
        self._priority_streak = 0
        self._history = []                 # list of HistoryRecord
        self._undo_stack = Stack()
        self._next_number = 1

    # ==================================================================
    # Read-only views
    # ==================================================================
    @property
    def total_seats(self) -> int:
        return self._total_seats

    @property
    def fairness_limit(self) -> int:
        return self._fairness_limit

    @property
    def max_active_per_contact(self) -> int:
        return self._max_active

    @_synchronized
    def get_seats(self) -> list:
        """Copies of all seats in seat-number order."""
        return [Seat(s.number, s.status, s.booking_id) for s in self._seats]

    @_synchronized
    def available_seat_numbers(self) -> list:
        return [s.number for s in self._seats if s.status == AVAILABLE]

    @_synchronized
    def booked_seat_numbers(self) -> list:
        return [s.number for s in self._seats if s.status == BOOKED]

    @_synchronized
    def get_statistics(self) -> dict:
        """Counts for the report screen. One O(n) pass over the booking records."""
        confirmed = cancelled = waiting = priority_waiting = 0
        for booking in self._records:
            if booking.status == CONFIRMED:
                confirmed += 1
            elif booking.status == CANCELLED:
                cancelled += 1
            elif booking.status == WAITING:
                waiting += 1
                if booking.priority != NORMAL:
                    priority_waiting += 1
        return {
            "total_seats": self._total_seats,
            "available_seats": self._free_count,
            "booked_seats": self._total_seats - self._free_count,
            "confirmed_bookings": confirmed,
            "cancellations": cancelled,
            "waiting_list_size": waiting,
            "priority_waiting": priority_waiting,
            "normal_waiting": waiting - priority_waiting,
            "total_requests": len(self._records),
        }

    # ==================================================================
    # Booking
    # ==================================================================
    @_synchronized
    def book_ticket(self, name, contact, seat_no=None, priority=NORMAL) -> Booking:
        """Book ONE seat (see ``book_tickets`` for the rules)."""
        seats = None if seat_no is None else [seat_no]
        return self.book_tickets(name, contact, seats, 1, priority)[0]

    @_synchronized
    def book_tickets(self, name, contact, seat_nos=None, count=1, priority=NORMAL) -> list:
        """Book several seats for one customer in a single all-or-nothing step.

        * ``seat_nos``: the exact seats wanted (list), or ``None`` to auto-assign
          the ``count`` lowest free seats. When given, it decides the quantity.
        * Each seat becomes its own ``Booking`` (own ID), so cancelling,
          searching and the waiting list keep working one seat at a time.
        * Enough free seats -> all are confirmed. No free seat at all -> every
          seat joins the waiting list (preferences ignored, as for one seat).
          Some but not enough free -> ``SeatUnavailableError``, nothing changes.
        * One contact may hold at most ``max_active_per_contact`` active seats.
        * The whole group is ONE undo step.
        """
        name = validate_name(name)
        contact = validate_contact(contact)
        priority = validate_priority(priority)
        if seat_nos is not None:
            if isinstance(seat_nos, (str, bytes)) or not hasattr(seat_nos, "__iter__"):
                raise ValidationError("Seats must be given as a list of seat numbers.")
            seat_nos = [validate_seat_number(x, self._total_seats) for x in seat_nos]
            if not seat_nos:
                raise ValidationError("Choose at least one seat.")
            if len(set(seat_nos)) != len(seat_nos):
                raise ValidationError("The same seat was listed more than once.")
            count = len(seat_nos)
        else:
            count = validate_seat_count(count, self._max_active)
        if count > self._max_active:
            raise ValidationError(
                f"You can request at most {self._max_active} seats at a time "
                f"(this also applies to the waiting list).")

        held = self._active_by_contact.get(contact, 0)
        if held + count > self._max_active:
            raise DuplicateBookingError(
                f"Contact {contact} already holds {held} active seat(s); the limit is "
                f"{self._max_active} per contact, so {count} more cannot be added.")

        group = []
        if self._free_count >= count:
            if seat_nos is None:
                seat_nos = self._first_free_seats(count)
            else:
                taken = [n for n in seat_nos if self._seats[n - 1].status == BOOKED]
                if taken:
                    raise SeatUnavailableError(
                        f"Seat(s) {', '.join(map(str, taken))} already booked. "
                        f"Available seats: {self._describe_free_seats()}")
            bookings = []
            for seat_no in seat_nos:
                booking = self._create_booking(name, contact, seat_no, CONFIRMED, priority)
                self._occupy(seat_no, booking)
                self._log(ACTION_BOOKED, booking)
                bookings.append(booking)
                group.append((booking.booking_id, seat_no))
            self._undo_stack.push(_UndoOp(
                _OP_BOOK_CONFIRMED, bookings[0].booking_id, seat_no=seat_nos[0], history_events=count, group=group))
        elif self._free_count == 0:
            bookings = []
            for _ in range(count):
                booking = self._create_booking(name, contact, None, WAITING, priority)
                self._add_to_waiting(booking)
                self._log(ACTION_WAITLISTED, booking, f"{priority} request waiting for a seat")
                bookings.append(booking)
                group.append((booking.booking_id, None))
            self._undo_stack.push(_UndoOp(
                _OP_BOOK_WAITLISTED, bookings[0].booking_id, history_events=count, group=group))
        else:
            raise SeatUnavailableError(
                f"Only {self._free_count} seat(s) are free but {count} were requested. "
                f"Ask for {self._free_count} or fewer, or wait until the show is full "
                f"to join the waiting list.")
        return [replace(b) for b in bookings]  # copies: callers cannot alter internal state

    # ==================================================================
    # Cancellation
    # ==================================================================
    @_synchronized
    def cancel_booking(self, booking_id) -> CancelResult:
        """Cancel a CONFIRMED or WAITING booking.

        Cancelling a confirmed booking releases its seat, which is given at
        once to the next eligible waiting customer (see module docstring).
        """
        booking = self._get_booking(validate_booking_id(booking_id))
        if booking.status == CANCELLED:
            raise AlreadyCancelledError(f"Booking {booking.booking_id} is already cancelled.")

        if booking.status == WAITING:
            prev_updated = {booking.booking_id: booking.updated_at}
            self._remove_from_waiting(booking)
            booking.status = CANCELLED
            booking.updated_at = self._clock()
            self._decrement_active(booking.contact)
            self._log(ACTION_CANCELLED, booking, "cancelled while on waiting list")
            self._undo_stack.push(_UndoOp(_OP_CANCEL_WAITING, booking.booking_id,
                                          prev_updated=prev_updated))
            return CancelResult(replace(booking))

        # CONFIRMED booking
        seat_no = booking.seat_no
        prev_streak = self._priority_streak
        prev_updated = {booking.booking_id: booking.updated_at}
        self._release(seat_no)
        booking.status = CANCELLED
        booking.updated_at = self._clock()
        self._decrement_active(booking.contact)
        self._log(ACTION_CANCELLED, booking, f"seat {seat_no} released")
        events = 1

        promoted = self._pop_next_waiting()
        if promoted is not None:
            prev_updated[promoted.booking_id] = promoted.updated_at
            promoted.status = CONFIRMED
            promoted.seat_no = seat_no
            promoted.updated_at = self._clock()
            self._occupy(seat_no, promoted)
            self._log(ACTION_PROMOTED, promoted, f"moved from waiting list to seat {seat_no}")
            events += 1

        self._undo_stack.push(_UndoOp(
            _OP_CANCEL_CONFIRMED, booking.booking_id, seat_no=seat_no,
            promoted_id=promoted.booking_id if promoted else None,
            prev_streak=prev_streak, history_events=events, prev_updated=prev_updated))
        return CancelResult(replace(booking), replace(promoted) if promoted else None)

    # ==================================================================
    # Search
    # ==================================================================
    @_synchronized
    def search_booking(self, booking_id, method="hash") -> Booking:
        """Find a booking by ID using the chosen algorithm.

        ``hash``   dictionary lookup, O(1) average (default)
        ``linear`` manual linear search over the record list, O(n)
        ``binary`` manual binary search; valid because ``_records`` is always
                   sorted by booking number, O(log n)
        """
        booking_id = validate_booking_id(booking_id)
        if method == "hash":
            booking = self._index.get(booking_id)
        elif method == "linear":
            pos = linear_search(self._records, lambda b: b.booking_id == booking_id)
            booking = self._records[pos] if pos != -1 else None
        elif method == "binary":
            pos = binary_search(self._records, _id_number(booking_id), key=lambda b: b.number)
            booking = self._records[pos] if pos != -1 else None
        else:
            raise ValidationError("Search method must be 'hash', 'linear' or 'binary'.")
        if booking is None:
            raise BookingNotFoundError(f"No booking found with ID {booking_id}.")
        return replace(booking)  # a copy: editing it does not change the system

    @_synchronized
    def find_bookings_by_customer(self, query) -> list:
        """All bookings whose name (case-insensitive) or contact equals ``query``."""
        matches = _customer_matcher(query)
        positions = linear_search_all(
            self._records, lambda b: matches(b.name, b.contact))
        return [replace(self._records[p]) for p in positions]

    # ==================================================================
    # History
    # ==================================================================
    @_synchronized
    def get_history(self, customer=None, sort_by="time", reverse=False) -> list:
        """Audit trail, optionally for one customer, optionally sorted.

        ``sort_by``: ``time`` (natural order), ``name`` or ``booking_id``;
        sorting uses the manual stable merge sort.
        """
        if sort_by not in ("time", "name", "booking_id"):
            raise ValidationError("sort_by must be 'time', 'name' or 'booking_id'.")
        records = list(self._history)
        if customer is not None and str(customer).strip():
            matches = _customer_matcher(customer)
            positions = linear_search_all(
                records, lambda r: matches(r.name, r.contact))
            records = [records[p] for p in positions]
        if sort_by == "name":
            records = merge_sort(records, key=lambda r: r.name.lower(), reverse=reverse)
        elif sort_by == "booking_id":
            records = merge_sort(records, key=_history_number, reverse=reverse)
        elif reverse:
            records.reverse()
        return [replace(r) for r in records]

    # ==================================================================
    # Waiting list views
    # ==================================================================
    @_synchronized
    def get_waiting_list(self) -> dict:
        """Priority list (service order), normal list (FIFO) and who is next."""
        priority = [self._index[item[2]] for item in self._priority_heap.to_sorted_list()]
        normal = [self._index[bid] for bid in self._normal_queue]
        nxt = self._peek_next_waiting()
        return {"priority": [replace(b) for b in priority],
                "normal": [replace(b) for b in normal],
                "next": replace(nxt) if nxt is not None else None}

    @_synchronized
    def waiting_count(self) -> int:
        return len(self._priority_heap) + len(self._normal_queue)

    # ==================================================================
    # Undo
    # ==================================================================
    @_synchronized
    def can_undo(self) -> bool:
        return not self._undo_stack.is_empty()

    @_synchronized
    def peek_undo(self) -> str:
        """Describe what the next undo would reverse."""
        if self._undo_stack.is_empty():
            raise NothingToUndoError("There is no operation to undo.")
        return self._describe_op(self._undo_stack.peek())

    @_synchronized
    def undo_last(self) -> str:
        """Reverse the most recent booking or cancellation (stack pop)."""
        if self._undo_stack.is_empty():
            raise NothingToUndoError("There is no operation to undo.")
        op = self._undo_stack.pop()
        description = self._describe_op(op)
        if op.kind == _OP_BOOK_CONFIRMED:
            self._undo_book_confirmed(op)
        elif op.kind == _OP_BOOK_WAITLISTED:
            self._undo_book_waitlisted(op)
        elif op.kind == _OP_CANCEL_CONFIRMED:
            self._undo_cancel_confirmed(op)
        else:
            self._undo_cancel_waiting(op)
        return description

    # ==================================================================
    # Persistence helpers (file I/O itself lives in storage.py)
    # ==================================================================
    @_synchronized
    def to_dict(self) -> dict:
        """Snapshot of everything that must survive a restart.

        Seats and both waiting lists are NOT stored: they are rebuilt from the
        booking records on load, so there is a single source of truth. The
        undo stack is intentionally not persisted.
        """
        return {
            "version": DATA_VERSION,
            "settings": {
                "total_seats": self._total_seats,
                "max_active_per_contact": self._max_active,
                "fairness_limit": self._fairness_limit,
            },
            "next_booking_number": self._next_number,
            "priority_streak": self._priority_streak,
            "bookings": [b.to_dict() for b in self._records],
            "history": [h.to_dict() for h in self._history],
        }

    @classmethod
    def from_dict(cls, data, clock=None) -> "BookingManager":
        """Rebuild a manager from ``to_dict`` output.

        Every persisted field is validated. ANY problem - wrong type, bad value,
        inconsistent records - is reported as ``StorageError`` (never a raw
        TypeError/ValueError), so the corruption-recovery in ``JsonStore`` always works.
        """
        try:
            return cls._build_from_dict(data, clock)
        except StorageError:
            raise
        except (TypeError, ValueError, KeyError, AttributeError, OverflowError,
                RecursionError, IndexError) as error:
            raise StorageError(f"Saved data is invalid: unexpected format ({error!r})") from error

    @classmethod
    def _build_from_dict(cls, data, clock) -> "BookingManager":
        def require(condition, message):
            if not condition:
                raise StorageError(f"Saved data is invalid: {message}")

        def is_int(value):
            return isinstance(value, int) and not isinstance(value, bool)

        def checked(validator, value, label):
            """Run a validator; the stored value must already be in its clean form."""
            try:
                cleaned = validator(value)
            except TicketSystemError as error:
                raise StorageError(f"Saved data is invalid: {label}: {error}") from error
            require(cleaned == value, f"{label} is not in its normal form ({value!r})")
            return cleaned

        require(isinstance(data, dict), "top level must be an object")
        require(data.get("version") == DATA_VERSION, "unsupported version")
        settings = data.get("settings")
        require(isinstance(settings, dict), "missing settings")
        try:
            manager = cls(settings.get("total_seats"),
                          settings.get("max_active_per_contact", DEFAULT_MAX_PER_CONTACT),
                          settings.get("fairness_limit", 3), clock=clock)
        except ValidationError as error:
            raise StorageError(f"Saved data is invalid: {error}") from error
        total = manager._total_seats

        raw_bookings = data.get("bookings")
        raw_history = data.get("history")
        require(isinstance(raw_bookings, list), "bookings must be a list")
        require(isinstance(raw_history, list), "history must be a list")

        loaded = []
        seen_numbers = set()
        for raw in raw_bookings:
            require(isinstance(raw, dict), "a booking entry is not an object")
            try:
                booking = Booking(**raw)
            except TypeError as error:
                raise StorageError(f"Saved data is invalid: bad booking fields ({error})") from error
            bid = booking.booking_id
            require(isinstance(bid, str) and len(bid) > 2 and bid[:2] == "BK"
                    and bid.isascii() and bid[2:].isdigit(), f"bad booking id {bid!r}")
            # One canonical spelling (BK00001, never BK1), so the string and the
            # number inside it identify a booking one-to-one.
            require(bid == f"BK{int(bid[2:]):05d}" and int(bid[2:]) >= 1,
                    f"booking id {bid!r} is not in canonical form BK00001")
            require(booking.number not in seen_numbers, f"duplicate booking id {bid}")
            seen_numbers.add(booking.number)
            require(isinstance(booking.status, str) and booking.status in BOOKING_STATUSES,
                    f"{bid}: unknown status")
            require(isinstance(booking.priority, str) and booking.priority in PRIORITY_LEVELS,
                    f"{bid}: unknown priority")
            checked(validate_name, booking.name, f"{bid}: name")
            checked(validate_contact, booking.contact, f"{bid}: contact")
            require(isinstance(booking.created_at, str) and isinstance(booking.updated_at, str),
                    f"{bid}: timestamps must be text")
            if booking.status == CONFIRMED:
                require(is_int(booking.seat_no) and 1 <= booking.seat_no <= total,
                        f"{bid}: confirmed booking needs a valid seat")
            elif booking.status == WAITING:
                require(booking.seat_no is None, f"{bid}: waiting booking cannot have a seat")
            else:  # CANCELLED keeps the seat it released, or None if it never had one
                require(booking.seat_no is None or (is_int(booking.seat_no)
                                                    and 1 <= booking.seat_no <= total),
                        f"{bid}: cancelled booking has an invalid seat number")
            loaded.append(booking)

        # Booking numbers must be ascending so binary search stays valid.
        loaded = merge_sort(loaded, key=lambda b: b.number)

        next_number = data.get("next_booking_number")
        require(is_int(next_number), "next_booking_number must be a number")
        require(next_number >= 1, "next_booking_number must be at least 1")
        require(not loaded or next_number > loaded[-1].number,
                "next_booking_number is not larger than existing booking numbers")
        streak = data.get("priority_streak", 0)
        require(is_int(streak) and streak >= 0, "priority_streak must be a non-negative number")

        for booking in loaded:
            manager._records.append(booking)
            manager._index[booking.booking_id] = booking
            if booking.status == CONFIRMED:
                seat = manager._seats[booking.seat_no - 1]
                require(seat.status == AVAILABLE, f"seat {booking.seat_no} assigned twice")
                manager._occupy(booking.seat_no, booking)
            if booking.status in (CONFIRMED, WAITING):
                manager._active_by_contact[booking.contact] = \
                    manager._active_by_contact.get(booking.contact, 0) + 1
        for contact, held in manager._active_by_contact.items():
            require(held <= manager._max_active,
                    f"contact {contact} holds {held} active seats, above the limit of "
                    f"{manager._max_active}")
        # Rebuild the waiting structures in arrival order.
        for booking in loaded:
            if booking.status == WAITING:
                manager._add_to_waiting(booking)
        require(manager._free_count == 0 or manager.waiting_count() == 0,
                "requests are waiting although seats are free")
        manager._next_number = next_number
        manager._priority_streak = streak

        for position, raw in enumerate(raw_history, start=1):
            label = f"history #{position}"
            require(isinstance(raw, dict), f"{label} is not an object")
            try:
                record = HistoryRecord(**raw)
            except TypeError as error:
                raise StorageError(f"Saved data is invalid: bad history fields ({error})") from error
            require(is_int(record.record_id), f"{label}: record_id must be a number")
            require(isinstance(record.action, str) and record.action in HISTORY_ACTIONS,
                    f"{label}: unknown action")
            require(isinstance(record.booking_id, str) and record.booking_id in manager._index,
                    f"{label}: unknown booking id")
            owner = manager._index[record.booking_id]
            require(record.name == owner.name and record.contact == owner.contact,
                    f"{label}: customer does not match booking {record.booking_id}")
            require(record.seat_no is None or (is_int(record.seat_no)
                                               and 1 <= record.seat_no <= total),
                    f"{label}: invalid seat number")
            require(isinstance(record.timestamp, str), f"{label}: timestamp must be text")
            require(isinstance(record.note, str), f"{label}: note must be text")
            record.record_id = position
            manager._history.append(record)
        return manager

    # ==================================================================
    # Internal helpers
    # ==================================================================
    def _get_booking(self, booking_id: str) -> Booking:
        booking = self._index.get(booking_id)
        if booking is None:
            raise BookingNotFoundError(f"No booking found with ID {booking_id}.")
        return booking

    def _create_booking(self, name, contact, seat_no, status, priority) -> Booking:
        number = self._next_number
        self._next_number += 1
        now = self._clock()
        booking = Booking(
            booking_id=f"BK{number:05d}", name=name, contact=contact, seat_no=seat_no,
            status=status, priority=priority, created_at=now, updated_at=now)
        self._records.append(booking)
        self._index[booking.booking_id] = booking
        self._active_by_contact[contact] = self._active_by_contact.get(contact, 0) + 1
        return booking

    def _destroy_booking(self, booking: Booking):
        """Remove a booking record entirely (only used by undo)."""
        position = binary_search(self._records, booking.number, key=lambda b: b.number)
        del self._records[position]
        del self._index[booking.booking_id]
        self._decrement_active(booking.contact)

    def _decrement_active(self, contact: str):
        remaining = self._active_by_contact.get(contact, 0) - 1
        if remaining > 0:
            self._active_by_contact[contact] = remaining
        else:
            self._active_by_contact.pop(contact, None)

    def _first_free_seats(self, count: int) -> list:
        """The ``count`` lowest free seat numbers (one scan, O(s))."""
        found = []
        for seat in self._seats:
            if seat.status == AVAILABLE:
                found.append(seat.number)
                if len(found) == count:
                    break
        return found

    def _describe_free_seats(self, limit=10) -> str:
        free = self.available_seat_numbers()
        text = ", ".join(str(n) for n in free[:limit])
        return text + (", ..." if len(free) > limit else "")

    def _occupy(self, seat_no: int, booking: Booking):
        seat = self._seats[seat_no - 1]
        seat.status = BOOKED
        seat.booking_id = booking.booking_id
        self._free_count -= 1

    def _release(self, seat_no: int):
        seat = self._seats[seat_no - 1]
        seat.status = AVAILABLE
        seat.booking_id = None
        self._free_count += 1

    def _log(self, action: str, booking: Booking, note: str = ""):
        self._history.append(HistoryRecord(
            record_id=len(self._history) + 1, action=action, booking_id=booking.booking_id,
            name=booking.name, contact=booking.contact, seat_no=booking.seat_no,
            timestamp=self._clock(), note=note))

    def _truncate_history(self, count: int):
        """Drop the newest ``count`` history lines.

        Invariant: every mutator appends its history lines and pushes its undo
        record in the same locked call, so the newest lines always belong to the
        operation being undone. Any new mutator must keep that pairing.
        """
        if count > 0:
            del self._history[-count:]

    # ---- waiting-list plumbing ---------------------------------------
    def _add_to_waiting(self, booking: Booking, restore: bool = False):
        """Insert a WAITING booking.

        ``restore`` is True when putting back a request that already had a place
        in line (undo / reload): the FIFO queue is then re-inserted by arrival
        number instead of appended at the tail.
        """
        if booking.priority == NORMAL:
            if restore:
                self._normal_queue.insert_sorted(booking.booking_id, key=_id_number)
            else:
                self._normal_queue.enqueue(booking.booking_id)
        else:
            self._priority_heap.push(
                (PRIORITY_LEVELS[booking.priority], booking.number, booking.booking_id))

    def _remove_from_waiting(self, booking: Booking):
        if booking.priority == NORMAL:
            self._normal_queue.remove(lambda bid: bid == booking.booking_id)
        else:
            self._priority_heap.remove(lambda item: item[2] == booking.booking_id)

    def _serves_priority_next(self) -> bool:
        has_priority = len(self._priority_heap) > 0
        has_normal = len(self._normal_queue) > 0
        return has_priority and (not has_normal or self._priority_streak < self._fairness_limit)

    def _peek_next_waiting(self) -> Optional[Booking]:
        if self.waiting_count() == 0:
            return None
        if self._serves_priority_next():
            return self._index[self._priority_heap.peek()[2]]
        return self._index[self._normal_queue.peek()]

    def _pop_next_waiting(self) -> Optional[Booking]:
        """Remove and return the next customer to receive a released seat."""
        if self.waiting_count() == 0:
            return None
        normal_waiting = len(self._normal_queue) > 0
        if self._serves_priority_next():
            booking_id = self._priority_heap.pop()[2]
            # the streak only matters while someone could be starved
            self._priority_streak = self._priority_streak + 1 if normal_waiting else 0
        else:
            booking_id = self._normal_queue.dequeue()
            self._priority_streak = 0
        return self._index[booking_id]

    # ---- undo plumbing -----------------------------------------------
    def _describe_op(self, op: _UndoOp) -> str:
        if op.kind == _OP_BOOK_CONFIRMED:
            ids = ", ".join(bid for bid, _ in op.group)
            seats = ", ".join(str(n) for _, n in op.group)
            return f"Booking {ids} (seat {seats}) will be removed and the seat(s) freed"
        if op.kind == _OP_BOOK_WAITLISTED:
            ids = ", ".join(bid for bid, _ in op.group)
            return f"Waiting-list request(s) {ids} will be removed"
        if op.kind == _OP_CANCEL_CONFIRMED:
            text = f"Cancellation of {op.booking_id} will be reversed (seat {op.seat_no} restored)"
            if op.promoted_id:
                text += f" and {op.promoted_id} returned to the waiting list"
            return text
        return f"Cancellation of waiting-list request {op.booking_id} will be reversed"

    def _undo_book_confirmed(self, op: _UndoOp):
        for booking_id, seat_no in reversed(op.group):  # newest first
            self._release(seat_no)
            self._destroy_booking(self._index[booking_id])
        self._truncate_history(op.history_events)

    def _undo_book_waitlisted(self, op: _UndoOp):
        for booking_id, _ in reversed(op.group):
            booking = self._index[booking_id]
            self._remove_from_waiting(booking)
            self._destroy_booking(booking)
        self._truncate_history(op.history_events)

    def _undo_cancel_confirmed(self, op: _UndoOp):
        booking = self._index[op.booking_id]
        if op.promoted_id is not None:
            promoted = self._index[op.promoted_id]
            self._release(op.seat_no)
            promoted.status = WAITING
            promoted.seat_no = None
            promoted.updated_at = op.prev_updated[promoted.booking_id]
            self._add_to_waiting(promoted, restore=True)
        booking.status = CONFIRMED
        booking.updated_at = op.prev_updated[booking.booking_id]
        self._occupy(op.seat_no, booking)
        self._active_by_contact[booking.contact] = \
            self._active_by_contact.get(booking.contact, 0) + 1
        self._priority_streak = op.prev_streak
        self._truncate_history(op.history_events)

    def _undo_cancel_waiting(self, op: _UndoOp):
        booking = self._index[op.booking_id]
        booking.status = WAITING
        booking.updated_at = op.prev_updated[booking.booking_id]
        self._add_to_waiting(booking, restore=True)
        self._active_by_contact[booking.contact] = \
            self._active_by_contact.get(booking.contact, 0) + 1
        self._truncate_history(op.history_events)
