# Smart Ticket Booking System

A console-based ticket reservation system written in Python to demonstrate
**Data Structures and Algorithms** on a real-world problem: seat management,
booking, cancellation, a FIFO waiting list, a priority queue, searching,
sorting, history, reports, undo and file persistence.

* Language: Python 3.11 or newer tested (developed on 3.13). **No third-party packages.**
* Interface: menu-driven console application.
* Tests: 106 `unittest` cases (the assignment asks for 15).

## Quick start

```bash
cd smart_ticket_system
python main.py                      # new system with 20 seats
python main.py --seats 30           # new system with 30 seats
python main.py --data my_show.json  # use a different save file
```

Bookings are saved automatically after every change and again when you exit
(option `0`). The next start loads `data/bookings.json` automatically.
`--seats` only applies when a new system is created; a loaded file keeps its
own seat count.

Run the automated tests:

```bash
python -m unittest discover -s . -t . -v
```

Regenerate the sample transcript (uses a temporary file, leaves no data behind):

```bash
python tools/record_demo.py > docs/sample_output.txt
```

## Using the application

| Menu | What it does |
|------|--------------|
| 1 View seats | Seat map (`[07]` = free seat 7, `[XX]` = booked) plus lists of free and booked seats |
| 2 Book a ticket | Asks name, 10-digit mobile number, seat(s) and priority. Type several seats (`3,4,5`) or press Enter and give a count to auto-assign the lowest free seats. Confirms them all, or adds the requests to the waiting list if every seat is booked |
| 3 Cancel a booking | Cancels by booking ID (confirmed or waiting). A released seat goes straight to the next customer on the waiting list |
| 4 View waiting list | Priority list, normal FIFO queue and who is served next |
| 5 Search bookings | By booking ID using hash lookup, linear search or binary search; or by customer name/contact |
| 6 Booking history | All records or one customer; sort by time, customer name or booking ID (merge sort) |
| 7 Reports | Total / available / booked seats, confirmed bookings, cancellations, waiting-list size |
| 8 Undo last operation | Reverses the latest booking or cancellation (stack) after showing what will happen |
| 9 Save data | Manual save (also automatic) |
| 0 Save and exit | |

### Rules worth knowing

* **Multi-seat booking:** one booking can cover up to 6 seats (`max_active_per_contact`,
  default 6). It is all-or-nothing: if any chosen seat is taken, or fewer seats are free
  than requested, nothing is booked. Each seat gets its own booking ID (so it can be
  cancelled separately) and the whole group is **one undo step**.
* **Seat limit per contact:** a contact number may hold at most 6 active (confirmed or
  waiting) seats; further requests are refused until some are cancelled.
* **Waiting list:** a request waits only when *every* seat is booked. When the show is
  completely full, all requested seats join the waiting list (in order) and are given the seats
  that get released. Waitlisted customers do not choose a seat.
* **Priority** (matters only while waiting): VIP first, then Senior, then Normal.
  Normal customers wait in a plain FIFO queue. After 3 consecutive priority
  promotions one Normal customer is served so the queue cannot starve
  (`fairness_limit`). Details are in `REPORT.md`.
* **Undo** covers bookings (confirmed or waitlisted) and cancellations (including the
  automatic promotion they cause). Multiple undos walk back step by step. The undo
  history is not saved, so it starts empty after a restart.
* **Validation:** names may use letters of any script (e.g. `सुनील शर्मा`, `அருண் குமார்`, `José`),
  spaces and `. ' -` (2-50 characters; stored in Unicode NFC form); contacts are Indian mobile numbers,
  10 digits starting with 6-9 (spaces, dashes and a `+91` or `91` prefix are accepted);
  booking IDs look like `BK00001`. Invalid input prints a message and never crashes or changes data.
* **Booking IDs are never reused.** Undo removes a booking but its ID stays retired, so an ID
  that was printed or sent to a customer can never point at a different person's ticket.
  IDs can therefore have gaps (BK00001, BK00003, ...).
* **Python versions:** the tests pass on Python 3.11, 3.12 and 3.13. The code uses nothing newer
  than 3.9 syntax, but 3.9 itself has not been tested.

## Project layout

```
smart_ticket_system/
├── main.py                       entry point (argument parsing, start-up)
├── ticket_system/
│   ├── booking_manager.py        BOOKING LOGIC - all rules, no printing, no files
│   ├── data_structures.py        hand-written Stack, Queue (linked list), MinHeap
│   ├── algorithms.py             linear search, binary search, merge sort
│   ├── validators.py             input validation
│   ├── models.py                 Seat, Booking, HistoryRecord, constants
│   ├── exceptions.py             custom error types
│   ├── storage.py                DATA MANAGEMENT - atomic JSON save / load
│   ├── display.py                text formatting (tables, seat map)
│   └── cli.py                    USER INTERACTION - menus and prompts
├── tests/                        106 unit tests
├── tools/record_demo.py          scripted session -> docs/sample_output.txt
├── docs/
│   ├── sample_output.txt         real transcript of a scripted session
│   └── test_results.txt          verbose output of the test run
├── README.md
└── REPORT.md                     DSA report, complexity analysis, viva notes
```

The three layers are separate: `cli.py` (interaction) calls `BookingManager`
(logic), and `storage.py` (data) saves/loads the manager's `to_dict()` snapshot.
`BookingManager` never prints or reads input, which is why it is easy to test.

## Sample input and output

`docs/sample_output.txt` is a complete transcript of the real application
(5 seats): booking, a duplicate and a taken-seat error, filling the plane, three
waiting-list requests (normal, VIP, senior), a cancellation that promotes the VIP,
all three search algorithms, sorted history, statistics, undo and invalid input.

Short excerpt:

```
Enter your choice: 3

CANCEL A BOOKING
Booking ID: BK00002
  Booking ID   : BK00002
  Customer     : Bala Iyer
  Seat number  : 1
  Status       : CONFIRMED
Cancel this booking? (y/n): y

Booking BK00002 cancelled.
Seat 1 was given to Gopal Rao (BK00007) from the waiting list.
```

## Screenshots / recording

The transcript above is real output, but screenshots must be taken on your own
machine: run `python main.py --seats 10 --data demo.json` and follow the
workflow in `docs/sample_output.txt` while a screen recorder or screenshot tool
is running (for example the first 25 inputs of `tools/record_demo.py`).
