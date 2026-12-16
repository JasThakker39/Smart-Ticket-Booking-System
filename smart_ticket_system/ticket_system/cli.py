"""Console user interface (user-interaction layer).

``TicketApp`` receives its input and output functions as arguments, so the
same code runs interactively, in automated tests and in the demo recorder.
All rules live in ``BookingManager``; this class only asks, calls, prints.
"""

from .display import (
    format_booking,
    format_bookings_table,
    format_history,
    format_seat_map,
    format_statistics,
    format_waiting_list,
)
from .exceptions import TicketSystemError
from .models import CONFIRMED, NORMAL, SENIOR, VIP
from .validators import validate_contact, validate_name

MENU = """
==================== SMART TICKET BOOKING SYSTEM ====================
  1. View seats                 6. Booking history
  2. Book a ticket              7. Reports and statistics
  3. Cancel a booking           8. Undo last operation
  4. View waiting list          9. Save data
  5. Search bookings            0. Save and exit
======================================================================"""

PRIORITY_CHOICES = {"1": NORMAL, "2": SENIOR, "3": VIP, "": NORMAL}


class TicketApp:
    def __init__(self, manager, store, input_fn=input, output_fn=print):
        self.manager = manager
        self.store = store
        self._input = input_fn
        self._print = output_fn

    # ------------------------------------------------------------------
    # main loop
    # ------------------------------------------------------------------
    def run(self):
        actions = {
            "1": self.view_seats, "2": self.book_ticket, "3": self.cancel_booking,
            "4": self.view_waiting_list, "5": self.search_bookings, "6": self.view_history,
            "7": self.view_statistics, "8": self.undo, "9": self.save,
        }
        try:
            while True:
                self._print(MENU)
                choice = self._ask("Enter your choice: ")
                if choice == "0":
                    break
                action = actions.get(choice)
                if action is None:
                    self._print("Invalid choice. Please enter a number from 0 to 9.")
                    continue
                try:
                    action()
                except TicketSystemError as error:
                    self._print(f"Error: {error}")
        except (EOFError, KeyboardInterrupt):
            self._print("\nInput closed - saving and exiting.")
        self._save_quietly(final=True)
        self._print("Data saved. Goodbye!")

    # ------------------------------------------------------------------
    # menu actions
    # ------------------------------------------------------------------
    def view_seats(self):
        seats = self.manager.get_seats()
        self._print("\nSEAT MAP")
        self._print(format_seat_map(seats))
        booked = self.manager.booked_seat_numbers()
        free = self.manager.available_seat_numbers()
        self._print(f"\nAvailable ({len(free)}): " + (", ".join(map(str, free)) or "none"))
        self._print(f"Booked    ({len(booked)}): " + (", ".join(map(str, booked)) or "none"))

    def book_ticket(self):
        self._print("\nBOOK A TICKET")
        name = self._ask_valid("Customer name: ", validate_name)
        if name is None:
            return
        contact = self._ask_valid("Contact number (10 digits): ", validate_contact)
        if contact is None:
            return

        limit = self.manager.max_active_per_contact
        seat_nos, count = None, 1
        if self.manager.available_seat_numbers():
            if limit > 1:
                self._print(f"You can book up to {limit} seats at once.")
            seat_text = self._ask(
                "Seat number(s), separated by commas e.g. 3,4,5 "
                "(press Enter to auto-assign): ")
            if seat_text:
                seat_nos = seat_text.replace(",", " ").split()
            else:
                count = self._ask("How many seats? [1]: ") or "1"
        else:
            self._print("All seats are booked - your request will join the waiting list.")
            count = self._ask("How many seats do you need? [1]: ") or "1"

        self._print("Priority (matters only on the waiting list): "
                    "1 = Normal, 2 = Senior citizen, 3 = VIP")
        choice = self._ask("Priority [1]: ")
        if choice not in PRIORITY_CHOICES:
            self._print("Unknown priority option - using Normal.")
        priority = PRIORITY_CHOICES.get(choice, NORMAL)

        bookings = self.manager.book_tickets(name, contact, seat_nos, count, priority)
        if bookings[0].status == CONFIRMED:
            seats = ", ".join(str(b.seat_no) for b in bookings)
            label = "Seat" if len(bookings) == 1 else "Seats"
            verb = "is" if len(bookings) == 1 else "are"
            self._print(f"\nBooking confirmed! {label} {seats} {verb} yours.")
        else:
            self._print(f"\nNo seats left - {len(bookings)} request(s) added to the waiting list "
                        f"({self.manager.waiting_count()} waiting in total).")
        if len(bookings) == 1:
            self._print(format_booking(bookings[0]))
        else:
            self._print(format_bookings_table(bookings))
        self._autosave()

    def cancel_booking(self):
        self._print("\nCANCEL A BOOKING")
        booking_id = self._ask("Booking ID: ")
        booking = self.manager.search_booking(booking_id)
        self._print(format_booking(booking))
        if self._ask("Cancel this booking? (y/n): ").lower() != "y":
            self._print("Cancellation aborted.")
            return
        result = self.manager.cancel_booking(booking_id)
        self._print(f"\nBooking {result.cancelled.booking_id} cancelled.")
        if result.promoted is not None:
            self._print(f"Seat {result.promoted.seat_no} was given to "
                        f"{result.promoted.name} ({result.promoted.booking_id}) "
                        f"from the waiting list.")
        self._autosave()

    def view_waiting_list(self):
        self._print("\nWAITING LIST")
        self._print(format_waiting_list(self.manager.get_waiting_list()))

    def search_bookings(self):
        self._print("\nSEARCH BOOKINGS")
        self._print("  1 = by booking ID (hash lookup)")
        self._print("  2 = by booking ID (linear search)")
        self._print("  3 = by booking ID (binary search)")
        self._print("  4 = by customer name or contact number")
        choice = self._ask("Search type [1]: ") or "1"
        methods = {"1": "hash", "2": "linear", "3": "binary"}
        if choice in methods:
            booking = self.manager.search_booking(self._ask("Booking ID: "), methods[choice])
            self._print(f"\nFound using {methods[choice]} search:")
            self._print(format_booking(booking))
        elif choice == "4":
            query = self._ask("Customer name or contact number: ")
            found = self.manager.find_bookings_by_customer(query)
            if not found:
                self._print("No bookings found for that customer.")
            else:
                self._print(f"\n{len(found)} booking(s) found:")
                self._print(format_bookings_table(found))
        else:
            self._print("Invalid search type.")

    def view_history(self):
        self._print("\nBOOKING HISTORY")
        customer = self._ask("Customer name or contact (press Enter for all records): ")
        self._print("Sort by: 1 = time (default), 2 = customer name, 3 = booking ID")
        sort_choice = self._ask("Sort option [1]: ") or "1"
        sort_by = {"1": "time", "2": "name", "3": "booking_id"}.get(sort_choice)
        if sort_by is None:
            self._print("Invalid sort option - using time order.")
            sort_by = "time"
        records = self.manager.get_history(customer or None, sort_by)
        if not records:
            self._print("No history records found.")
            return
        self._print(f"\n{len(records)} record(s), sorted by {sort_by.replace('_', ' ')}:")
        self._print(format_history(records))

    def view_statistics(self):
        self._print("\nREPORTS AND STATISTICS")
        self._print(format_statistics(self.manager.get_statistics()))

    def undo(self):
        self._print("\nUNDO LAST OPERATION")
        self._print(f"Next undo: {self.manager.peek_undo()}.")
        if self._ask("Undo it? (y/n): ").lower() != "y":
            self._print("Undo aborted.")
            return
        self.manager.undo_last()
        self._print("Operation undone.")
        self._autosave()

    def save(self):
        self.store.save(self.manager)
        self._print(f"Data saved to {self.store.path}.")

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _ask(self, prompt: str) -> str:
        return self._input(prompt).strip()

    def _ask_valid(self, prompt, validator, attempts=3):
        """Ask until ``validator`` accepts the answer; give up after ``attempts``."""
        for attempt in range(attempts):
            try:
                return validator(self._ask(prompt))
            except TicketSystemError as error:
                self._print(f"  Invalid input: {error}")
        self._print("Too many invalid attempts - returning to the menu.")
        return None

    def _autosave(self):
        self._save_quietly(final=False)

    def _save_quietly(self, final: bool):
        try:
            self.store.save(self.manager)
        except TicketSystemError as error:
            self._print(f"Warning: could not save data ({error}).")
