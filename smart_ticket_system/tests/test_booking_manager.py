"""Tests for the booking rules: booking, cancellation, waiting list, priority,
search, history, statistics, undo and thread safety."""

import threading
import unittest

from ticket_system.booking_manager import BookingManager
from ticket_system.exceptions import (
    AlreadyCancelledError,
    BookingNotFoundError,
    DuplicateBookingError,
    InvalidSeatError,
    NothingToUndoError,
    SeatUnavailableError,
    ValidationError,
)
from ticket_system.models import CANCELLED, CONFIRMED, NORMAL, SENIOR, VIP, WAITING


def phone(n: int) -> str:
    return f"98765{n:05d}"


def person(n: int) -> str:
    """Valid customer name for number n (names may not contain digits)."""
    return f"Person {chr(64 + n)}"


def make_manager(seats=3, **kwargs):
    kwargs.setdefault("max_active_per_contact", 1)  # classic one-seat-per-contact rules
    ticks = iter(range(1, 100000))
    return BookingManager(seats, clock=lambda: f"t{next(ticks):05d}", **kwargs)


def core(data):
    """Saved state without the ID counter. Undo restores everything EXCEPT the counter,
    which never goes backwards, so an ID is never handed out twice."""
    data = dict(data)
    data.pop("next_booking_number")
    return data


def cur(manager, booking):
    """Current state of a booking (public reads return copies, not live objects)."""
    return manager.search_booking(booking.booking_id)


def fill(manager, count, start=1):
    """Book ``count`` customers into the lowest free seats."""
    return [manager.book_ticket(person(n), phone(n)) for n in range(start, start + count)]


class BookingTests(unittest.TestCase):
    def test_book_specific_and_auto_seats(self):
        """A chosen seat is used; otherwise the lowest free seat is assigned."""
        m = make_manager(5)
        a = m.book_ticket("Asha Rao", phone(1), seat_no=4)
        b = m.book_ticket("Bala Iyer", phone(2))
        self.assertEqual((a.seat_no, b.seat_no), (4, 1))
        self.assertEqual((a.status, a.booking_id, b.booking_id), (CONFIRMED, "BK00001", "BK00002"))
        self.assertEqual(m.available_seat_numbers(), [2, 3, 5])
        self.assertEqual(m.booked_seat_numbers(), [1, 4])

    def test_booking_ids_are_unique(self):
        """Every booking receives a different ID."""
        m = make_manager(10)
        ids = [b.booking_id for b in fill(m, 10)]
        self.assertEqual(len(set(ids)), 10)

    def test_same_seat_cannot_be_booked_twice(self):
        """Booking a taken seat raises and leaves the system unchanged."""
        m = make_manager(3)
        m.book_ticket("Asha Rao", phone(1), seat_no=2)
        before = m.get_statistics()
        with self.assertRaises(SeatUnavailableError):
            m.book_ticket("Bala Iyer", phone(2), seat_no=2)
        self.assertEqual(m.get_statistics(), before)
        self.assertEqual(len(m.get_history()), 1)

    def test_invalid_seat_numbers_rejected(self):
        """Seat 0, beyond capacity and non-numeric seats raise InvalidSeatError."""
        m = make_manager(3)
        for bad in (0, 4, -2, "x"):
            with self.assertRaises(InvalidSeatError):
                m.book_ticket("Asha Rao", phone(1), seat_no=bad)
        self.assertEqual(m.get_statistics()["total_requests"], 0)

    def test_invalid_customer_details_rejected(self):
        """Bad name, contact or priority creates no booking."""
        m = make_manager(3)
        with self.assertRaises(ValidationError):
            m.book_ticket("", phone(1))
        with self.assertRaises(ValidationError):
            m.book_ticket("Asha Rao", "123")
        with self.assertRaises(ValidationError):
            m.book_ticket("Asha Rao", phone(1), priority="GOLD")
        self.assertEqual(m.get_statistics()["total_requests"], 0)

    def test_duplicate_booking_blocked_until_cancelled(self):
        """One active booking per contact; allowed again after cancelling."""
        m = make_manager(3)
        first = m.book_ticket("Asha Rao", phone(1))
        with self.assertRaises(DuplicateBookingError):
            m.book_ticket("Asha R", phone(1))
        m.cancel_booking(first.booking_id)
        again = m.book_ticket("Asha Rao", phone(1))
        self.assertEqual(again.status, CONFIRMED)

    def test_duplicate_limit_is_configurable(self):
        """max_active_per_contact=2 allows two bookings but not three."""
        m = make_manager(5, max_active_per_contact=2)
        m.book_ticket("Asha Rao", phone(1))
        m.book_ticket("Asha Rao", phone(1))
        with self.assertRaises(DuplicateBookingError):
            m.book_ticket("Asha Rao", phone(1))

    def test_duplicate_applies_to_waiting_requests(self):
        """A customer already on the waiting list cannot join it again."""
        m = make_manager(1)
        fill(m, 1)
        m.book_ticket("Wait One", phone(2))
        with self.assertRaises(DuplicateBookingError):
            m.book_ticket("Wait One", phone(2))


class WaitingListTests(unittest.TestCase):
    def test_full_system_adds_to_waiting_list(self):
        """When every seat is booked, new requests wait without a seat."""
        m = make_manager(2)
        fill(m, 2)
        waiting = m.book_ticket("Late Comer", phone(3))
        self.assertEqual((waiting.status, waiting.seat_no), (WAITING, None))
        self.assertEqual(m.get_statistics()["waiting_list_size"], 1)
        self.assertEqual(m.get_statistics()["available_seats"], 0)

    def test_released_seat_goes_to_first_in_line(self):
        """Cancellation promotes waiting customers in FIFO order."""
        m = make_manager(2)
        first, second = fill(m, 2)
        w1 = m.book_ticket("Wait One", phone(3))
        w2 = m.book_ticket("Wait Two", phone(4))
        result = m.cancel_booking(first.booking_id)
        self.assertEqual(result.promoted.booking_id, w1.booking_id)
        self.assertEqual((cur(m, w1).status, cur(m, w1).seat_no), (CONFIRMED, first.seat_no))
        self.assertEqual(cur(m, w2).status, WAITING)
        result = m.cancel_booking(second.booking_id)
        self.assertEqual(result.promoted.booking_id, w2.booking_id)
        self.assertEqual(m.waiting_count(), 0)

    def test_cancel_with_empty_waiting_list_frees_seat(self):
        """Without anyone waiting the seat simply becomes available."""
        m = make_manager(2)
        a, _ = fill(m, 2)
        result = m.cancel_booking(a.booking_id)
        self.assertIsNone(result.promoted)
        self.assertEqual(m.available_seat_numbers(), [a.seat_no])
        self.assertEqual(cur(m, a).status, CANCELLED)

    def test_cancelling_a_waiting_request(self):
        """A waiting request can be cancelled; the queue closes the gap."""
        m = make_manager(1)
        seat_holder = fill(m, 1)[0]
        w1 = m.book_ticket("Wait One", phone(2))
        w2 = m.book_ticket("Wait Two", phone(3))
        m.cancel_booking(w1.booking_id)
        self.assertEqual(cur(m, w1).status, CANCELLED)
        result = m.cancel_booking(seat_holder.booking_id)
        self.assertEqual(result.promoted.booking_id, w2.booking_id)

    def test_priority_customers_are_served_first_in_priority_order(self):
        """VIP beats SENIOR beats NORMAL; equal levels are first-come-first-served."""
        m = make_manager(1, fairness_limit=10)
        holder = fill(m, 1)[0]
        normal = m.book_ticket("Normal One", phone(2))
        senior = m.book_ticket("Senior One", phone(3), priority=SENIOR)
        vip_late = m.book_ticket("Vip Late", phone(4), priority=VIP)
        vip_early_seq = [vip_late]
        order = []
        current = holder
        for _ in range(3):
            result = m.cancel_booking(current.booking_id)
            order.append(result.promoted.booking_id)
            current = result.promoted
        self.assertEqual(order, [vip_late.booking_id, senior.booking_id, normal.booking_id])
        self.assertEqual(vip_early_seq[0].priority, VIP)

    def test_same_priority_level_is_fifo(self):
        """Two VIPs are served in arrival order."""
        m = make_manager(1, fairness_limit=10)
        holder = fill(m, 1)[0]
        v1 = m.book_ticket("Vip One", phone(2), priority=VIP)
        v2 = m.book_ticket("Vip Two", phone(3), priority=VIP)
        self.assertEqual(m.cancel_booking(holder.booking_id).promoted.booking_id, v1.booking_id)
        self.assertEqual(m.cancel_booking(v1.booking_id).promoted.booking_id, v2.booking_id)

    def test_fairness_limit_prevents_starvation(self):
        """After 'fairness_limit' priority promotions one NORMAL customer is served."""
        m = make_manager(1, fairness_limit=2)
        holder = fill(m, 1)[0]
        normal = m.book_ticket("Normal One", phone(2))
        vips = [m.book_ticket(person(n), phone(10 + n), priority=VIP) for n in range(1, 5)]
        served = []
        current = holder
        for _ in range(5):
            promoted = m.cancel_booking(current.booking_id).promoted
            served.append(promoted.booking_id)
            current = promoted
        expected = [vips[0].booking_id, vips[1].booking_id, normal.booking_id,
                    vips[2].booking_id, vips[3].booking_id]
        self.assertEqual(served, expected)

    def test_waiting_list_view_and_next(self):
        """get_waiting_list shows both lists and who is next."""
        m = make_manager(1)
        fill(m, 1)
        normal = m.book_ticket("Normal One", phone(2))
        vip = m.book_ticket("Vip One", phone(3), priority=VIP)
        view = m.get_waiting_list()
        self.assertEqual([b.booking_id for b in view["priority"]], [vip.booking_id])
        self.assertEqual([b.booking_id for b in view["normal"]], [normal.booking_id])
        self.assertEqual(view["next"].booking_id, vip.booking_id)


class CancellationErrorTests(unittest.TestCase):
    def test_cancel_nonexistent_booking(self):
        """Unknown IDs raise BookingNotFoundError; malformed IDs raise ValidationError."""
        m = make_manager(2)
        with self.assertRaises(BookingNotFoundError):
            m.cancel_booking("BK99999")
        with self.assertRaises(ValidationError):
            m.cancel_booking("hello")

    def test_cancel_twice_rejected(self):
        """A booking cannot be cancelled a second time."""
        m = make_manager(2)
        booking = fill(m, 1)[0]
        m.cancel_booking(booking.booking_id)
        with self.assertRaises(AlreadyCancelledError):
            m.cancel_booking(booking.booking_id)

    def test_cancel_accepts_lowercase_id(self):
        """IDs are case-insensitive."""
        m = make_manager(2)
        booking = fill(m, 1)[0]
        result = m.cancel_booking(booking.booking_id.lower())
        self.assertEqual(result.cancelled.status, CANCELLED)


class SearchAndHistoryTests(unittest.TestCase):
    def setUp(self):
        self.m = make_manager(6)
        self.bookings = fill(self.m, 5)

    def test_all_three_search_methods_agree(self):
        """hash, linear and binary search find the same booking."""
        for booking in self.bookings:
            for method in ("hash", "linear", "binary"):
                found = self.m.search_booking(booking.booking_id, method)
                self.assertEqual(found, booking)
                self.assertIsNot(found, booking)

    def test_search_missing_and_bad_method(self):
        """Missing IDs raise BookingNotFoundError with every method; bad method is rejected."""
        for method in ("hash", "linear", "binary"):
            with self.assertRaises(BookingNotFoundError):
                self.m.search_booking("BK00099", method)
        with self.assertRaises(ValidationError):
            self.m.search_booking("BK00001", "magic")

    def test_find_by_customer_name_or_contact(self):
        """Customers can be found by name (any case) or phone number."""
        self.assertEqual(len(self.m.find_bookings_by_customer("person c")), 1)
        self.assertEqual(self.m.find_bookings_by_customer(phone(4))[0].name, "Person D")
        self.assertEqual(self.m.find_bookings_by_customer("nobody"), [])

    def test_customer_lookup_cleans_phone_and_name_the_same_way_everywhere(self):
        """+91, spaces and dashes work for both booking search and history filtering."""
        for query in ("+91 98765-00003", "98765 00003", "PERSON  C", " person c "):
            self.assertEqual([b.booking_id for b in self.m.find_bookings_by_customer(query)],
                             ["BK00003"], msg=query)
            self.assertEqual([r.booking_id for r in self.m.get_history(customer=query)],
                             ["BK00003"], msg=query)

    def test_seat_count_limit_message_also_covers_waiting_list(self):
        """Asking for too many seats while the show is full explains the limit."""
        m = make_manager(1, max_active_per_contact=2)
        fill(m, 1)
        with self.assertRaises(ValidationError) as ctx:
            m.book_tickets("Late Group", phone(9), count=3)
        self.assertIn("waiting list", str(ctx.exception))

    def test_history_records_bookings_and_cancellations(self):
        """History logs each booking and cancellation in order."""
        self.m.cancel_booking("BK00002")
        actions = [(r.action, r.booking_id) for r in self.m.get_history()]
        self.assertEqual(actions[:2], [("BOOKED", "BK00001"), ("BOOKED", "BK00002")])
        self.assertEqual(actions[-1], ("CANCELLED", "BK00002"))
        self.assertEqual([r.record_id for r in self.m.get_history()], list(range(1, 7)))

    def test_history_for_customer_and_sorting(self):
        """History can be filtered per customer and sorted by name or booking ID."""
        m = make_manager(5)
        m.book_ticket("Zara Khan", phone(1))
        m.book_ticket("Anil Das", phone(2))
        m.book_ticket("Meera Nair", phone(3))
        self.assertEqual([r.name for r in m.get_history(sort_by="name")],
                         ["Anil Das", "Meera Nair", "Zara Khan"])
        self.assertEqual([r.booking_id for r in m.get_history(sort_by="booking_id", reverse=True)],
                         ["BK00003", "BK00002", "BK00001"])
        self.assertEqual([r.name for r in m.get_history(customer="anil das")], ["Anil Das"])
        self.assertEqual(m.get_history(customer="nobody"), [])
        with self.assertRaises(ValidationError):
            m.get_history(sort_by="colour")

    def test_statistics(self):
        """Statistics count seats, confirmed, cancelled and waiting correctly."""
        m = make_manager(2)
        a, _ = fill(m, 2)
        m.book_ticket("Wait One", phone(3))
        m.book_ticket("Vip One", phone(4), priority=VIP)
        m.cancel_booking(a.booking_id)  # promotes the VIP? no: fairness -> VIP first
        stats = m.get_statistics()
        self.assertEqual(stats["total_seats"], 2)
        self.assertEqual(stats["available_seats"], 0)
        self.assertEqual(stats["booked_seats"], 2)
        self.assertEqual(stats["confirmed_bookings"], 2)
        self.assertEqual(stats["cancellations"], 1)
        self.assertEqual(stats["waiting_list_size"], 1)
        self.assertEqual(stats["total_requests"], 4)


class UndoTests(unittest.TestCase):
    def snapshot(self, m):
        data = m.to_dict()
        return data["bookings"], data["history"], \
            m.available_seat_numbers(), m.get_waiting_list()["next"]

    def test_undo_with_nothing_to_undo(self):
        """Undo on a fresh system raises NothingToUndoError."""
        m = make_manager(2)
        self.assertFalse(m.can_undo())
        with self.assertRaises(NothingToUndoError):
            m.undo_last()
        with self.assertRaises(NothingToUndoError):
            m.peek_undo()

    def test_undo_confirmed_booking(self):
        """Undoing a booking frees the seat, removes the record and reuses the ID."""
        m = make_manager(3)
        before = self.snapshot(m)
        m.book_ticket("Asha Rao", phone(1))
        m.undo_last()
        self.assertEqual(self.snapshot(m), before)
        again = m.book_ticket("Asha Rao", phone(1))
        self.assertEqual(again.booking_id, "BK00002")  # BK00001 is never handed out twice

    def test_undo_waitlisted_booking(self):
        """Undoing a waitlisted request removes it from the waiting list."""
        m = make_manager(1)
        fill(m, 1)
        before = self.snapshot(m)
        m.book_ticket("Wait One", phone(2), priority=VIP)
        m.undo_last()
        self.assertEqual(self.snapshot(m), before)
        self.assertEqual(m.waiting_count(), 0)

    def test_undo_cancellation_without_waiting_list(self):
        """Undoing a cancellation restores the booking and its seat."""
        m = make_manager(3)
        booking = fill(m, 2)[0]
        before = self.snapshot(m)
        m.cancel_booking(booking.booking_id)
        m.undo_last()
        self.assertEqual(self.snapshot(m), before)
        self.assertEqual(cur(m, booking).status, CONFIRMED)

    def test_undo_cancellation_returns_promoted_customer_to_front(self):
        """The promoted customer goes back to their exact place in the queue."""
        m = make_manager(1)
        holder = fill(m, 1)[0]
        w1 = m.book_ticket("Wait One", phone(2))
        w2 = m.book_ticket("Wait Two", phone(3))
        before = self.snapshot(m)
        m.cancel_booking(holder.booking_id)
        self.assertEqual(cur(m, w1).status, CONFIRMED)
        m.undo_last()
        self.assertEqual(self.snapshot(m), before)
        self.assertEqual([b.booking_id for b in m.get_waiting_list()["normal"]],
                         [w1.booking_id, w2.booking_id])
        self.assertEqual(cur(m, holder).status, CONFIRMED)
        self.assertEqual(cur(m, holder).seat_no, 1)

    def test_undo_restores_fairness_counter(self):
        """After undoing a priority promotion the fairness streak is as before."""
        m = make_manager(1, fairness_limit=1)
        holder = fill(m, 1)[0]
        normal = m.book_ticket("Normal One", phone(2))
        vip = m.book_ticket("Vip One", phone(3), priority=VIP)
        m.cancel_booking(holder.booking_id)       # VIP promoted, streak 1
        m.undo_last()                             # streak back to 0
        result = m.cancel_booking(holder.booking_id)
        self.assertEqual(result.promoted.booking_id, vip.booking_id)
        self.assertEqual(cur(m, normal).status, WAITING)

    def test_undo_cancelling_a_waiting_request(self):
        """A cancelled waiting request returns to its original queue position."""
        m = make_manager(1)
        fill(m, 1)
        w1 = m.book_ticket("Wait One", phone(2))
        w2 = m.book_ticket("Wait Two", phone(3))
        m.cancel_booking(w1.booking_id)
        m.undo_last()
        self.assertEqual([b.booking_id for b in m.get_waiting_list()["normal"]],
                         [w1.booking_id, w2.booking_id])
        with self.assertRaises(DuplicateBookingError):
            m.book_ticket("Wait One", phone(2))

    def test_multi_level_undo_unwinds_everything(self):
        """Repeated undo returns the system to its empty initial state."""
        m = make_manager(2)
        initial = self.snapshot(m)
        a, b = fill(m, 2)
        m.book_ticket("Wait One", phone(3))
        m.book_ticket("Vip One", phone(4), priority=VIP)
        m.cancel_booking(a.booking_id)
        m.cancel_booking(b.booking_id)
        while m.can_undo():
            m.undo_last()
        self.assertEqual(self.snapshot(m), initial)

    def test_failed_operations_are_not_undoable(self):
        """Errors push nothing on the undo stack."""
        m = make_manager(2)
        with self.assertRaises(BookingNotFoundError):
            m.cancel_booking("BK00042")
        self.assertFalse(m.can_undo())


class IdReuseTests(unittest.TestCase):
    def test_ids_are_never_reused_after_undo(self):
        """An undone booking's ID is retired: the next customer gets a NEW ID."""
        m = make_manager(3)
        gone = m.book_ticket("Asha Rao", phone(1))
        m.undo_last()
        newer = m.book_ticket("Bala Iyer", phone(2))
        self.assertNotEqual(gone.booking_id, newer.booking_id)
        with self.assertRaises(BookingNotFoundError):
            m.search_booking(gone.booking_id)  # the old ID points at nobody
        with self.assertRaises(BookingNotFoundError):
            m.cancel_booking(gone.booking_id)  # so it can never cancel a stranger's ticket

    def test_counter_never_decreases_and_survives_reload(self):
        m = make_manager(4, max_active_per_contact=4)
        seen = []
        for _ in range(3):
            m.book_tickets("Asha Rao", phone(1), count=2)
            seen.append(m.to_dict()["next_booking_number"])
            m.undo_last()
            seen.append(m.to_dict()["next_booking_number"])
        self.assertEqual(seen, sorted(seen))
        reloaded = BookingManager.from_dict(m.to_dict())
        fresh = reloaded.book_ticket("Bala Iyer", phone(2))
        self.assertEqual(fresh.booking_id, f"BK{seen[-1]:05d}")

    def test_binary_search_still_works_with_gaps_in_ids(self):
        m = make_manager(8, max_active_per_contact=4)
        m.book_tickets("Asha Rao", phone(1), count=2)
        m.undo_last()
        kept = m.book_tickets("Bala Iyer", phone(2), count=3)
        for booking in kept:
            self.assertEqual(m.search_booking(booking.booking_id, "binary").seat_no, booking.seat_no)
        self.assertEqual(BookingManager.from_dict(m.to_dict()).to_dict(), m.to_dict())


class DefensiveCopyTests(unittest.TestCase):
    """Public read methods hand out copies; editing them never changes the system."""

    def setUp(self):
        self.m = make_manager(2)
        self.first, self.second = fill(self.m, 2)
        self.waiting = self.m.book_ticket("Wait One", phone(3), priority=VIP)
        self.normal = self.m.book_ticket("Wait Two", phone(4))
        self.before = self.m.to_dict()

    def vandalise(self, booking):
        booking.status = CANCELLED
        booking.name = "Hacked"
        booking.seat_no = 99
        booking.priority = "X"

    def test_search_returns_a_copy(self):
        for method in ("hash", "linear", "binary"):
            self.vandalise(self.m.search_booking("BK00001", method))
        self.assertEqual(self.m.to_dict(), self.before)
        self.assertEqual(self.m.get_statistics()["confirmed_bookings"], 2)

    def test_customer_search_returns_copies(self):
        for booking in self.m.find_bookings_by_customer(phone(1)):
            self.vandalise(booking)
        self.assertEqual(self.m.to_dict(), self.before)

    def test_waiting_list_returns_copies(self):
        view = self.m.get_waiting_list()
        for booking in view["priority"] + view["normal"] + [view["next"]]:
            self.vandalise(booking)
        self.assertEqual(self.m.to_dict(), self.before)
        self.assertEqual(self.m.get_waiting_list()["next"].booking_id, self.waiting.booking_id)

    def test_history_returns_copies(self):
        for record in self.m.get_history():
            record.action = "CANCELLED"
            record.name = "Hacked"
        self.assertEqual(self.m.to_dict(), self.before)

    def test_results_of_book_and_cancel_are_copies(self):
        m = make_manager(3)
        booked = m.book_ticket("Asha Rao", phone(1))
        self.vandalise(booked)
        result = m.cancel_booking("BK00001")
        self.vandalise(result.cancelled)
        self.assertEqual(m.search_booking("BK00001").status, CANCELLED)
        self.assertEqual(m.search_booking("BK00001").name, "Asha Rao")
        self.assertEqual(m.get_statistics()["available_seats"], 3)

    def test_manager_still_works_after_vandalism(self):
        self.vandalise(self.m.search_booking("BK00001"))
        result = self.m.cancel_booking("BK00001")
        self.assertEqual(result.promoted.booking_id, self.waiting.booking_id)


class MultiSeatTests(unittest.TestCase):
    def test_book_several_chosen_seats_at_once(self):
        """Three chosen seats -> three confirmed bookings with consecutive IDs."""
        m = make_manager(8, max_active_per_contact=4)
        group = m.book_tickets("Asha Rao", phone(1), seat_nos=[5, 2, "7"])
        self.assertEqual([b.seat_no for b in group], [5, 2, 7])
        self.assertEqual([b.booking_id for b in group], ["BK00001", "BK00002", "BK00003"])
        self.assertTrue(all(b.status == CONFIRMED for b in group))
        self.assertEqual(m.booked_seat_numbers(), [2, 5, 7])
        self.assertEqual(len(m.get_history()), 3)

    def test_auto_assign_count_takes_lowest_free_seats(self):
        """count=3 with seat 2 taken gets seats 1, 3, 4."""
        m = make_manager(6, max_active_per_contact=4)
        m.book_ticket("Bala Iyer", phone(2), seat_no=2)
        group = m.book_tickets("Asha Rao", phone(1), count=3)
        self.assertEqual([b.seat_no for b in group], [1, 3, 4])

    def test_group_is_all_or_nothing(self):
        """One taken seat in the list rejects the entire group; nothing changes."""
        m = make_manager(6, max_active_per_contact=4)
        m.book_ticket("Bala Iyer", phone(2), seat_no=3)
        before = m.to_dict()
        with self.assertRaises(SeatUnavailableError):
            m.book_tickets("Asha Rao", phone(1), seat_nos=[2, 3, 4])
        self.assertEqual(m.to_dict(), before)

    def test_group_input_errors(self):
        """Repeated seats, bad seats, empty list, bad or too-large counts are rejected."""
        m = make_manager(6, max_active_per_contact=3)
        for kwargs in ({"seat_nos": [1, 1]}, {"seat_nos": [1, 9]}, {"seat_nos": []},
                       {"seat_nos": "12"}, {"count": 0}, {"count": "x"}, {"count": 4},
                       {"seat_nos": [1, 2, 3, 4]}):
            with self.assertRaises(ValidationError, msg=str(kwargs)):
                m.book_tickets("Asha Rao", phone(1), **kwargs)
        self.assertEqual(m.get_statistics()["total_requests"], 0)

    def test_per_contact_seat_limit_counts_every_seat(self):
        """Limit 3: a group of 2 then another 2 is refused; 1 more is fine."""
        m = make_manager(10, max_active_per_contact=3)
        m.book_tickets("Asha Rao", phone(1), count=2)
        with self.assertRaises(DuplicateBookingError):
            m.book_tickets("Asha Rao", phone(1), count=2)
        m.book_tickets("Asha Rao", phone(1), count=1)
        self.assertEqual(m.get_statistics()["booked_seats"], 3)

    def test_not_enough_free_seats_is_refused(self):
        """Asking for more seats than are free (but not zero) raises with a clear message."""
        m = make_manager(4, max_active_per_contact=4)
        m.book_tickets("Asha Rao", phone(1), count=3)
        with self.assertRaises(SeatUnavailableError) as ctx:
            m.book_tickets("Bala Iyer", phone(2), count=2)
        self.assertIn("Only 1", str(ctx.exception))
        self.assertEqual(m.waiting_count(), 0)

    def test_full_show_waitlists_the_whole_group_in_order(self):
        """With no free seat every requested seat waits, and seats are released one by one."""
        m = make_manager(2, max_active_per_contact=4)
        first, second = fill(m, 2)
        group = m.book_tickets("Late Group", phone(9), count=2)
        self.assertEqual([b.status for b in group], [WAITING, WAITING])
        self.assertEqual(m.waiting_count(), 2)
        r1 = m.cancel_booking(first.booking_id)
        self.assertEqual(r1.promoted.booking_id, group[0].booking_id)
        r2 = m.cancel_booking(second.booking_id)
        self.assertEqual(r2.promoted.booking_id, group[1].booking_id)

    def test_one_undo_reverses_a_confirmed_group(self):
        """A single undo removes all seats of the group and restores the ID counter."""
        m = make_manager(6, max_active_per_contact=4)
        before = m.to_dict()
        m.book_tickets("Asha Rao", phone(1), count=3)
        self.assertIn("BK00001, BK00002, BK00003", m.peek_undo())
        m.undo_last()
        self.assertEqual(core(m.to_dict()), core(before))
        self.assertFalse(m.can_undo())

    def test_one_undo_reverses_a_waitlisted_group(self):
        """Undo removes every waiting request of the group."""
        m = make_manager(2, max_active_per_contact=4)
        fill(m, 2)
        before = m.to_dict()
        m.book_tickets("Late Group", phone(9), count=3, priority=VIP)
        m.undo_last()
        self.assertEqual(core(m.to_dict()), core(before))
        self.assertEqual(m.waiting_count(), 0)

    def test_group_survives_save_and_load(self):
        """Every seat of a group is stored and restored."""
        m = make_manager(6, max_active_per_contact=4)
        m.book_tickets("Asha Rao", phone(1), count=3)
        loaded = BookingManager.from_dict(m.to_dict())
        self.assertEqual(loaded.booked_seat_numbers(), [1, 2, 3])
        with self.assertRaises(DuplicateBookingError):
            loaded.book_tickets("Asha Rao", phone(1), count=2)

    def test_default_limit_allows_a_family_booking(self):
        """The default manager lets one contact book several seats."""
        m = BookingManager(10)
        self.assertEqual(len(m.book_tickets("Asha Rao", phone(1), count=4)), 4)


class RandomisedConsistencyTests(unittest.TestCase):
    def check_invariants(self, m):
        stats = m.get_statistics()
        seats = m.get_seats()
        free = [x for x in seats if x.status == "AVAILABLE"]
        self.assertEqual(len(free), stats["available_seats"])
        self.assertEqual(stats["confirmed_bookings"], stats["booked_seats"])
        if stats["waiting_list_size"]:
            self.assertEqual(stats["available_seats"], 0)  # nobody waits while a seat is free
        view = m.get_waiting_list()
        self.assertEqual(len(view["priority"]) + len(view["normal"]), stats["waiting_list_size"])
        for seat in seats:
            if seat.status == "BOOKED":
                booking = m.search_booking(seat.booking_id)
                self.assertEqual((booking.status, booking.seat_no), (CONFIRMED, seat.number))
        self.assertEqual(BookingManager.from_dict(m.to_dict()).to_dict(), m.to_dict())

    def test_random_operations_keep_system_consistent(self):
        """500 random books/cancels/undos never break an invariant; full undo restores the start."""
        import random
        rng = random.Random(2024)
        m = make_manager(4, fairness_limit=2)
        initial = m.to_dict()
        for step in range(500):
            roll = rng.random()
            try:
                if roll < 0.45:
                    n = rng.randint(1, 30)
                    m.book_ticket(person(rng.randint(1, 26)), phone(n),
                                  priority=rng.choice([NORMAL, NORMAL, SENIOR, VIP]))
                elif roll < 0.8:
                    top = m.to_dict()["next_booking_number"] - 1  # IDs may have gaps after undo
                    if top:
                        m.cancel_booking(f"BK{rng.randint(1, top):05d}")
                else:
                    m.undo_last()
            except (DuplicateBookingError, AlreadyCancelledError, NothingToUndoError,
                    BookingNotFoundError):
                pass
            self.check_invariants(m)
        while m.can_undo():
            m.undo_last()
            self.check_invariants(m)
        # every operation was undoable, so the system is back to its initial state
        self.assertEqual(core(m.to_dict()), core(initial))


class ConcurrencyTests(unittest.TestCase):
    def test_two_threads_cannot_book_the_same_seat(self):
        """Many simultaneous requests for one seat -> exactly one succeeds."""
        m = make_manager(3)
        results = []
        barrier = threading.Barrier(8)

        def attempt(n):
            barrier.wait()
            try:
                m.book_ticket(person(n), phone(n), seat_no=2)
                results.append("ok")
            except SeatUnavailableError:
                results.append("taken")

        threads = [threading.Thread(target=attempt, args=(n,)) for n in range(1, 9)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results.count("ok"), 1)
        self.assertEqual(results.count("taken"), 7)
        self.assertEqual(m.booked_seat_numbers(), [2])


if __name__ == "__main__":
    unittest.main()
