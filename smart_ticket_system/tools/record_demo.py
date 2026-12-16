"""Run a scripted session of the real console app and print a transcript.

Usage (from the project folder):
    python tools/record_demo.py > docs/sample_output.txt

The typed answers are echoed after each prompt so the transcript reads like a
real terminal session. A temporary data file is used, so nothing is left behind.
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ticket_system.booking_manager import BookingManager  # noqa: E402
from ticket_system.cli import TicketApp  # noqa: E402
from ticket_system.storage import JsonStore  # noqa: E402

ANSWERS = [
    "1",                                                      # view empty seat map
    "2", "Asha Rao", "9876543210", "3", "1",                  # one seat: seat 3 (BK00001)
    "2", "Bala Iyer", "91234 56780", "1, 2", "1",             # TWO seats at once (BK00002-3)
    "2", "Asha Rao", "9876543210", "4,5,1", "1",              # would exceed 3 seats -> error
    "2", "Chitra Menon", "9988776655", "1,4", "1",            # seat 1 taken -> whole group refused
    "2", "Chitra Menon", "9988776655", "4,5", "1",            # seats 4 and 5 (BK00004-5) -> full
    "1",                                                      # full seat map
    "2", "Dev Patel", "9871234560", "2", "1",                 # full: 2 normal requests wait (BK00006-7)
    "2", "Gopal Rao", "9700000002", "1", "3",                 # 1 VIP request waits (BK00008)
    "4",                                                      # waiting list
    "3", "BK00002", "y",                                      # cancel one seat -> VIP promoted
    "4",                                                      # waiting list after promotion
    "5", "3", "BK00008",                                      # binary search by ID
    "5", "4", "chitra menon",                                 # search by customer (2 seats)
    "5", "2", "BK00099",                                      # missing ID -> error
    "6", "", "2",                                             # history sorted by name
    "7",                                                      # statistics
    "8", "y",                                                 # undo the cancellation
    "4",                                                      # waiting list restored
    "2", "Esha Gupta", "9812345670", "1", "1",                # full: joins waiting list
    "8", "y",                                                 # undo that request
    "7",                                                      # statistics again
    "3", "bk00099",                                           # cancel unknown ID -> error
    "2", "R2D2", "x", "!",                                    # three invalid names -> menu
    "0",                                                      # save and exit
]


def main():
    answers = iter(ANSWERS)

    def scripted_input(prompt):
        answer = next(answers)
        print(f"{prompt}{answer}")
        return answer

    with tempfile.TemporaryDirectory() as folder:
        store = JsonStore(os.path.join(folder, "bookings.json"))
        manager = BookingManager(5, max_active_per_contact=3)
        print("No saved data found - started a new system with 5 seats.")
        TicketApp(manager, store, input_fn=scripted_input).run()


if __name__ == "__main__":
    main()
