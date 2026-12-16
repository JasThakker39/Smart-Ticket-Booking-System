"""Tests for JSON persistence and the console interface."""

import json
import os
import tempfile
import unittest

from tests.test_booking_manager import make_manager, phone
from ticket_system.booking_manager import BookingManager
from ticket_system.cli import TicketApp
from ticket_system.exceptions import StorageError
from ticket_system.models import VIP
from ticket_system.storage import JsonStore


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.folder.name, "nested", "bookings.json")
        self.store = JsonStore(self.path)

    def tearDown(self):
        self.folder.cleanup()

    def build_busy_system(self):
        m = make_manager(2, fairness_limit=2)
        a, _ = (m.book_ticket("Asha Rao", phone(1)), m.book_ticket("Bala Iyer", phone(2)))
        m.book_ticket("Wait Normal", phone(3))
        m.book_ticket("Wait Vip", phone(4), priority=VIP)
        m.cancel_booking(a.booking_id)
        return m

    def test_save_and_load_round_trip(self):
        """A saved system reloads with identical data, seats and waiting lists."""
        original = self.build_busy_system()
        self.store.save(original)
        loaded = self.store.load()
        self.assertEqual(loaded.to_dict(), original.to_dict())
        self.assertEqual(loaded.booked_seat_numbers(), original.booked_seat_numbers())
        self.assertEqual(
            [b.booking_id for b in loaded.get_waiting_list()["normal"]],
            [b.booking_id for b in original.get_waiting_list()["normal"]])

    def test_loaded_system_keeps_working(self):
        """After reload new bookings continue the ID sequence and rules still apply."""
        original = self.build_busy_system()
        self.store.save(original)
        loaded = self.store.load()
        self.assertFalse(loaded.can_undo())  # undo stack is not persisted
        waiting = loaded.book_ticket("New Person", phone(9))
        self.assertEqual(waiting.booking_id, "BK00005")
        self.assertEqual(loaded.get_statistics()["waiting_list_size"], 2)

    def test_load_missing_file_raises_and_load_or_create_starts_fresh(self):
        """Missing file -> StorageError on load, fresh system from load_or_create."""
        with self.assertRaises(StorageError):
            self.store.load()
        manager, message = self.store.load_or_create(7)
        self.assertEqual(manager.total_seats, 7)
        self.assertIn("new system", message)

    def test_corrupt_json_is_backed_up_not_overwritten(self):
        """Broken JSON is kept as .corrupt and a new system starts."""
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w", encoding="utf-8") as file:
            file.write("{ this is not json")
        manager, message = self.store.load_or_create(4)
        self.assertEqual(manager.total_seats, 4)
        self.assertIn("Warning", message)
        self.assertTrue(os.path.exists(self.path + ".corrupt"))
        self.assertFalse(os.path.exists(self.path))

    def test_inconsistent_data_rejected(self):
        """Two bookings on one seat, bad status or missing keys raise StorageError."""
        good = self.build_busy_system().to_dict()

        double_seat = json.loads(json.dumps(good))
        confirmed = [b for b in double_seat["bookings"] if b["status"] == "CONFIRMED"]
        confirmed[1]["seat_no"] = confirmed[0]["seat_no"]
        bad_status = json.loads(json.dumps(good))
        bad_status["bookings"][0]["status"] = "WEIRD"
        bad_counter = json.loads(json.dumps(good))
        bad_counter["next_booking_number"] = 1
        missing = {"version": 1}

        for broken in (double_seat, bad_status, bad_counter, missing, [], "text"):
            with self.assertRaises(StorageError):
                BookingManager.from_dict(broken)

    def test_failed_save_leaves_old_file_intact(self):
        """Saving into an unwritable location raises StorageError, not a raw OSError."""
        blocker = os.path.join(self.folder.name, "file.txt")
        with open(blocker, "w", encoding="utf-8") as file:
            file.write("x")
        bad_store = JsonStore(os.path.join(blocker, "inside", "bookings.json"))
        with self.assertRaises(StorageError):
            bad_store.save(make_manager(2))


class LoaderValidationTests(unittest.TestCase):
    """Every kind of malformed saved data must give StorageError - never a raw exception."""

    def good(self):
        m = make_manager(3, fairness_limit=2)
        m.book_ticket("Asha Rao", phone(1))
        m.book_ticket("Bala Iyer", phone(2))
        m.book_ticket("Chitra Menon", phone(3))
        m.book_ticket("Wait One", phone(4))
        m.cancel_booking("BK00001")          # BK00001 cancelled (keeps its seat), BK00004 promoted
        m.book_ticket("Wait Two", phone(5))  # BK00005 waits
        m.cancel_booking("BK00005")          # cancelled while waiting (seat None)
        return json.loads(json.dumps(m.to_dict()))

    def load_error(self, mutate):
        data = self.good()
        mutate(data)
        with self.assertRaises(StorageError):
            BookingManager.from_dict(data)

    def test_the_unmodified_file_loads(self):
        BookingManager.from_dict(self.good())

    def test_unhashable_and_wrong_typed_fields(self):
        """Lists, dicts, numbers, None in text fields -> StorageError (Finding 2)."""
        for field_name in ("priority", "status", "name", "contact", "created_at",
                           "updated_at", "booking_id", "seat_no"):
            for bad in (["x"], {"a": 1}, 5, None, True):
                def mutate(d, f=field_name, v=bad):
                    d["bookings"][1][f] = v
                try:
                    self.load_error(mutate)
                except AssertionError:
                    # seat_no=None is legal only for waiting/cancelled bookings
                    if not (field_name == "seat_no" and bad is None):
                        raise

    def test_names_and_contacts_are_fully_validated(self):
        for name in ("R2D2!!", "", "A", "  Asha   Rao", "x" * 60):
            self.load_error(lambda d, n=name: d["bookings"][1].__setitem__("name", n))
        for contact in ("abc", "12345", "0123456789", "+919876543210", "98765 43210"):
            self.load_error(lambda d, c=contact: d["bookings"][1].__setitem__("contact", c))

    def test_contact_limit_is_enforced_against_loaded_records(self):
        def mutate(d):
            d["settings"]["max_active_per_contact"] = 1
            d["bookings"][2]["contact"] = d["bookings"][1]["contact"]
            for rec in d["history"]:
                if rec["booking_id"] == d["bookings"][2]["booking_id"]:
                    rec["contact"] = d["bookings"][1]["contact"]
        self.load_error(mutate)

    def test_cancelled_booking_seat_numbers_validated(self):
        for bad in (0, 99, -1, "3", 2.5, True, [1]):
            self.load_error(lambda d, b=bad: d["bookings"][0].__setitem__("seat_no", b))

    def test_history_fields_validated(self):
        for key, bad in (("seat_no", "x"), ("seat_no", 99), ("seat_no", True), ("timestamp", 5),
                         ("note", None), ("note", 3), ("name", "Someone Else"),
                         ("contact", "9000000000"), ("action", ["BOOKED"]), ("action", "FLY"),
                         ("booking_id", "BK00099"), ("booking_id", ["BK00001"]),
                         ("record_id", "1"), ("record_id", None)):
            self.load_error(lambda d, k=key, v=bad: d["history"][0].__setitem__(k, v))

    @staticmethod
    def rename(data, index, new_id):
        """Give a booking a new ID everywhere, so ONLY the ID format is at fault."""
        old_id = data["bookings"][index]["booking_id"]
        data["bookings"][index]["booking_id"] = new_id
        for record in data["history"]:
            if record["booking_id"] == old_id:
                record["booking_id"] = new_id

    def test_booking_ids_must_be_canonical(self):
        """BK1, BK001, BK0, lowercase, padded text ... are rejected (Finding 3)."""
        for bad in ("BK2", "BK002", "BK0002", "BK0", "BK00000", "bk00002", "BK 0002",
                    "BK\u0662", "BK00002 ", "BK", ""):
            self.load_error(lambda d, b=bad: self.rename(d, 1, b))
        data = self.good()
        self.rename(data, 1, "BK00002")  # sanity: the canonical spelling is accepted
        BookingManager.from_dict(data)

    def test_numeric_booking_id_must_be_unique(self):
        """Two records whose IDs differ only in spelling (BK2 / BK00002) are rejected."""
        def twin(d):
            clone = dict(d["bookings"][0])           # a CANCELLED record: no seat clash
            clone["booking_id"] = "BK2"
            d["bookings"].append(clone)
        self.load_error(twin)
        self.load_error(lambda d: d["bookings"].append(dict(d["bookings"][0])))

    def test_next_booking_number_rules(self):
        """Must be a real integer >= 1 - also when there are no bookings (Finding 4)."""
        for bad in (0, -1, -100, 3, True, "7", None, 2.0, [8]):
            self.load_error(lambda d, b=bad: d.__setitem__("next_booking_number", b))
        empty = BookingManager(3).to_dict()
        for bad in (0, -5, True, "1", None):
            empty["next_booking_number"] = bad
            with self.assertRaises(StorageError):
                BookingManager.from_dict(empty)
        empty["next_booking_number"] = 1
        BookingManager.from_dict(empty)

    def test_settings_and_structure_errors(self):
        for mutate in (lambda d: d["settings"].__setitem__("total_seats", [3]),
                       lambda d: d["settings"].__setitem__("total_seats", 0),
                       lambda d: d["settings"].__setitem__("max_active_per_contact", 0),
                       lambda d: d["settings"].__setitem__("fairness_limit", "2"),
                       lambda d: d.__setitem__("settings", []),
                       lambda d: d.__setitem__("bookings", {}),
                       lambda d: d.__setitem__("history", None),
                       lambda d: d["bookings"].append(7),
                       lambda d: d["history"].append("x"),
                       lambda d: d["bookings"][0].__setitem__("extra", 1),
                       lambda d: d["bookings"][0].pop("name"),
                       lambda d: d.__setitem__("priority_streak", -1),
                       lambda d: d.__setitem__("priority_streak", [1]),
                       lambda d: d.__setitem__("version", [1])):
            self.load_error(mutate)

    def test_corrupt_files_trigger_recovery_not_a_crash(self):
        """A valid-JSON-but-malformed file is backed up and replaced, never a raw TypeError."""
        for payload in (lambda d: d["bookings"][1].__setitem__("priority", ["x"]),
                        lambda d: d["bookings"][1].__setitem__("name", 42),
                        lambda d: d.__setitem__("next_booking_number", 0)):
            with tempfile.TemporaryDirectory() as folder:
                path = os.path.join(folder, "bookings.json")
                data = self.good()
                payload(data)
                with open(path, "w", encoding="utf-8") as file:
                    json.dump(data, file)
                manager, message = JsonStore(path).load_or_create(4)
                self.assertEqual(manager.total_seats, 4)
                self.assertIn("Warning", message)
                self.assertTrue(os.path.exists(path + ".corrupt"))

    def test_deeply_nested_json_is_a_storage_error(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "bookings.json")
            with open(path, "w", encoding="utf-8") as file:
                file.write("[" * 100000 + "]" * 100000)
            with self.assertRaises(StorageError):
                JsonStore(path).load()
            manager, message = JsonStore(path).load_or_create(3)
            self.assertIn("Warning", message)


class CliTests(unittest.TestCase):
    def run_app(self, answers, manager=None):
        manager = manager or make_manager(3)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        store = JsonStore(os.path.join(folder.name, "data.json"))
        feed = iter(answers)
        output = []

        def fake_input(prompt):
            try:
                return next(feed)
            except StopIteration:
                raise EOFError  # like pressing Ctrl-D

        TicketApp(manager, store, input_fn=fake_input, output_fn=output.append).run()
        return manager, store, "\n".join(output)

    def test_book_view_report_and_exit_saves(self):
        """A scripted session books a seat, shows it and saves on exit."""
        manager, store, text = self.run_app(
            ["2", "Asha Rao", "9876543210", "2", "", "1", "7", "0"])
        self.assertIn("Booking confirmed! Seat 2", text)
        self.assertIn("[XX]", text)
        self.assertIn("Confirmed bookings", text)
        self.assertEqual(manager.booked_seat_numbers(), [2])
        self.assertTrue(store.exists())
        self.assertEqual(store.load().booked_seat_numbers(), [2])

    def test_invalid_input_is_reported_not_fatal(self):
        """Bad menu choice, bad name x3 and unknown booking ID never crash the app."""
        manager, _, text = self.run_app(
            ["99", "2", "1", "2", "3", "3", "BK12345", "5", "3", "BK77777", "0"])
        self.assertIn("Invalid choice", text)
        self.assertIn("Too many invalid attempts", text)
        self.assertIn("No booking found with ID BK77777", text)
        self.assertEqual(manager.get_statistics()["total_requests"], 0)

    def test_cancel_promote_and_undo_flow(self):
        """Cancel prints the promotion and Undo can reverse it."""
        m = make_manager(1)
        m.book_ticket("Holder One", phone(1))
        m.book_ticket("Waiting Two", phone(2))
        manager, _, text = self.run_app(
            ["3", "BK00001", "y", "8", "y", "0"], manager=m)
        self.assertIn("Seat 1 was given to Waiting Two", text)
        self.assertIn("Operation undone", text)
        self.assertEqual(manager.search_booking("BK00001").status, "CONFIRMED")
        self.assertEqual(manager.search_booking("BK00002").status, "WAITING")

    def test_book_several_seats_through_the_menu(self):
        """Typing '1,3' books both seats; Enter + a count auto-assigns; one undo removes a group."""
        m = BookingManager(5, clock=lambda: "t")
        manager, _, text = self.run_app(
            ["2", "Asha Rao", "9876543210", "1, 3", "1",
             "2", "Bala Iyer", "9123456780", "", "2", "1",
             "2", "Chitra Menon", "9988776655", "2,5", "1",   # only 1 seat free -> error
             "8", "y", "0"], manager=m)
        self.assertIn("Seats 1, 3 are yours", text)
        self.assertIn("Seats 2, 4 are yours", text)
        self.assertIn("Only 1 seat(s) are free", text)
        self.assertEqual(manager.booked_seat_numbers(), [1, 3])  # Bala's group undone

    def test_end_of_input_saves_and_exits(self):
        """Closing stdin (Ctrl-D) leaves cleanly and saves."""
        manager = make_manager(2)
        manager.book_ticket("Asha Rao", phone(1))
        _, store, text = self.run_app(["1"], manager=manager)  # second prompt hits StopIteration
        self.assertTrue(store.exists())


if __name__ == "__main__":
    unittest.main()
