"""Entry point:  python main.py [--data FILE] [--seats N]"""

import argparse
import os
import sys

from ticket_system.cli import TicketApp
from ticket_system.storage import JsonStore

DEFAULT_DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "data", "bookings.json")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Smart Ticket Booking System")
    parser.add_argument("--data", default=DEFAULT_DATA_FILE,
                        help="JSON file used to save and load bookings "
                             "(default: data/bookings.json)")
    parser.add_argument("--seats", type=int, default=20,
                        help="number of seats for a NEW system (default: 20); "
                             "ignored when a saved file is loaded")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if not 1 <= args.seats <= 10_000:
        print("Error: --seats must be between 1 and 10000.")
        return 2
    store = JsonStore(args.data)
    manager, message = store.load_or_create(args.seats)
    print(message)
    TicketApp(manager, store).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
