# Smart Ticket Booking System - DSA Report

Notation: **s** = number of seats, **n** = booking records, **w** = requests on the
waiting list, **h** = history records.

## 1. How the problem maps to data structures

| Need | Structure | Where | Why this one | Alternatives considered |
|------|-----------|-------|--------------|-------------------------|
| Seat status by seat number | **List** of `Seat` objects, index = seat - 1 | `_seats` | O(1) access by seat number; capacity is fixed | `dict` (no benefit for dense 1..s keys); bitmap (smaller, but loses the booking ID link) |
| All booking records, in order | **List** of `Booking` kept sorted by booking number | `_records` | IDs are issued increasingly, so appending keeps it sorted; this makes **binary search** valid | linked list (no random access, so no binary search) |
| Fast lookup by booking ID | **Dictionary / hash map** `id -> Booking` | `_index` | O(1) average lookup, used by cancel, search and undo | balanced tree (O(log n), but ordered iteration is not needed) |
| Seat limit per customer | Dictionary `contact -> active seat count` | `_active_by_contact` | O(1) check on every booking, no scan of all records | scanning `_records` (O(n)) |
| Waiting list for normal customers | **Queue** (singly linked list with head and tail) | `_normal_queue` | Required FIFO order; enqueue and dequeue are both O(1) | `list.pop(0)` (O(n) dequeue); `collections.deque` (fine, but the assignment wants the structure understood) |
| Waiting list for VIP / senior customers | **Min-heap** (binary heap in a list) | `_priority_heap` | Always gives the most important waiting customer in O(log w); ties are broken by arrival number | sorted list (O(w) insert); one heap for everyone (would drop strict FIFO for normal customers) |
| Undo | **Stack** (LIFO) of `_UndoOp` records | `_undo_stack` | The newest operation must be undone first, which is exactly LIFO | full state snapshots (O(n) memory per step) |
| Search by ID | Hash lookup, **linear search**, **binary search** | `search_booking` | Shows all three and their trade-offs | - |
| Sort history by name / ID | **Merge sort** (manual, stable) | `algorithms.merge_sort` | Guaranteed O(n log n); stable, so equal names keep chronological order | quick sort (O(n^2) worst case, unstable); insertion sort (O(n^2)) |

Python's `sorted`, `list.sort`, `bisect`, `heapq` and `deque` are **not** used for
these jobs; they are written by hand in `data_structures.py` and `algorithms.py`.

## 2. Key design decisions

### 2.1 One source of truth
Bookings are the only persisted state. Seats, the waiting queue, the heap and the
per-contact counters are *rebuilt* from the bookings when a file is loaded, so a
saved file can never disagree with itself. `from_dict` also validates the file
(unknown status, seat used twice, waiting customers while seats are free, ...) and
raises `StorageError` instead of loading bad data.

### 2.1b Encapsulation: reads return copies
`BookingManager` owns its `Booking` / `HistoryRecord` objects. Every public read
(`search_booking`, `find_bookings_by_customer`, `get_waiting_list`, `get_history`, and the
results of `book_tickets` / `cancel_booking`) returns **copies** (`dataclasses.replace`), so
caller code can never edit a booking without going through a booking rule. Seats were already
copied. Cost: O(1) per returned object. Tests vandalise every kind of returned object and
check that the system state is unchanged.

### 2.1c Input rules
Names accept letters and combining marks of any script (Unicode categories L and M, so Hindi,
Tamil, accented Latin etc. work) and are stored in NFC form. Contacts must be Indian mobile
numbers (10 digits, first digit 6-9; `+91`/`91` prefix accepted).

### 2.1d Strict loading
`from_dict` validates *every* persisted field and reports any problem as `StorageError`
(a final safety net converts unexpected `TypeError`/`ValueError`/... too, so the
corruption-recovery in `JsonStore` always runs):
* booking IDs must be canonical (`BK00001`, not `BK1`), so the text and the number inside it
  identify a booking one-to-one (needed by binary search and ID sequencing);
* names and contacts must pass the same validators used for new bookings and already be in
  cleaned form; priority/status/action must be text from the allowed sets (no unhashable values);
* seat numbers of confirmed *and* cancelled bookings must be real seats; seats are not shared;
* no contact may hold more active seats than the configured limit;
* `next_booking_number` must be an integer >= 1 and above every existing booking number;
* every history entry must have valid types, refer to a real booking and match its customer.

### 2.2 Waiting list and priority rules
1. A request waits only if **all** seats are booked (waitlisted requests are not seat-specific).
2. Each customer has a priority: **VIP (1)**, **SENIOR (2)**, **NORMAL (3)**.
3. VIP and SENIOR requests go into the **heap**, ordered by `(level, arrival number)`:
   VIP before SENIOR, first-come-first-served inside one level.
4. NORMAL requests go into the **FIFO queue**.
5. When a seat is released the heap is served first, **but** after `fairness_limit`
   (default 3) consecutive priority promotions, one NORMAL customer is served if one
   is waiting. The counter resets when a NORMAL customer is served or when nobody
   normal is waiting.
6. If the heap is empty, the queue behaves as a pure FIFO. The assignment's
   "FIFO waiting list" is therefore exact for normal customers; priority only
   lets paying/elderly customers overtake, never indefinitely.

### 2.3 Undo with a stack
Every successful booking or cancellation pushes one `_UndoOp` containing exactly what
is needed to reverse it (booking ID(s), seat(s), who was promoted, the old fairness counter,
old timestamps, how many history lines were added). `undo_last()` pops it:

| Operation | Undo does |
|-----------|-----------|
| Confirmed booking | frees the seat, deletes the record, removes its history line. The ID stays **retired** (the counter never goes back) |
| Waitlisted booking | removes it from the queue/heap, deletes the record |
| Cancel confirmed seat | restores the booking to its seat; if a waiting customer was promoted into it, that customer returns to their *original* place in line |
| Cancel waiting request | puts it back at its original place in the queue/heap |

Because operations are undone strictly in reverse order (LIFO), the system is
returned to the exact previous state. A randomised test performs 500 random
operations, checks the invariants after every step, undoes everything and verifies
the final state equals the initial state (except the ID counter, see below).
Failed operations (validation errors, unknown IDs) change nothing and push nothing.

**IDs are never reused.** Earlier versions rolled the counter back on undo, so after undoing
BK00001 the next customer would receive BK00001 as well. If the first ID had already been
printed or sent, its holder could cancel a stranger's ticket. The counter now only moves
forward; undo leaves a gap. Gaps are harmless: records stay sorted by number, so binary search
still works, and the loader only requires `next_booking_number` to exceed every existing number.

### 2.3b Multi-seat bookings
`book_tickets` books N seats in one locked call. All checks (names, seats, per-contact limit,
availability) run **before** any change, so a failure leaves nothing half-booked. Each seat is
its own `Booking` record, which keeps cancellation, search, the waiting list and persistence
unchanged; the group is tied together only by its single undo record (a list of
`(booking_id, seat)` pairs, undone newest-first). Cost: O(s + N) to pick/check seats.
If the show is full, N waiting requests are enqueued in order; if it is only partly full and
cannot fit N seats, the request is refused with a clear message instead of splitting the group.

### 2.4 Preventing duplicate seat bookings
A seat is booked only through `_occupy`, after checking `Seat.status`, and all public
mutators run under one `threading.RLock`. Validation happens **before** any change, so
an error never leaves half-finished state.

### 2.5 Persistence
JSON file written atomically (temporary file in the same folder + `os.replace`).
A damaged file is renamed to `*.corrupt` and a new system starts, so data is never
silently overwritten. The application saves after each change and on exit.

## 3. Complexity analysis

`n` = booking records, `s` = seats, `w` = waiting requests, `h` = history records.

| Operation | Time | Extra space | Notes |
|-----------|------|-------------|-------|
| Display seats | O(s) | O(s) | copies seats for the caller |
| Book, seat chosen | O(1) average | O(1) | seat check, dict inserts, list append |
| Book, auto seat | O(s) | O(1) | linear scan for lowest free seat (see section 5 for O(log s)) |
| Book, joins normal queue | O(1) | O(1) | linked-list enqueue |
| Book, joins priority heap | O(log w) | O(1) | sift-up |
| Duplicate check | O(1) average | - | dictionary |
| Cancel confirmed seat | O(1) + promotion | O(1) | promotion: heap pop O(log w) or queue dequeue O(1) |
| Cancel waiting request | O(w) | O(1) | find the entry in queue / heap, then repair |
| Search by ID - hash | O(1) average, O(n) worst | O(1) | |
| Search by ID - linear | O(n) | O(1) | |
| Search by ID - binary | O(log n) | O(1) | requires the sorted `_records` list |
| Find customer by name/contact | O(n) | O(k) | linear scan, k matches |
| History for one customer | O(h) | O(k) | linear filter |
| History sorted | O(h log h) | O(h) | merge sort |
| View waiting list | O(w log w) | O(w) | heap is cloned and drained to show service order |
| Statistics | O(n) | O(1) | one pass (could be O(1) with counters) |
| Undo | O(1) to O(w) | O(1) | stack pop plus the same cost as the reversed operation; removing a booking uses binary search O(log n) |
| Save | O(n + h) | O(n + h) | JSON serialisation |
| Load | O(n log n + h) | O(n + h) | merge sort restores order, then rebuild structures |
| **Total memory** | | **O(s + n + h + u)** | `u` = undo records kept this session |

Merge sort: best / average / worst O(n log n), space O(n), stable.
Binary search: O(log n) because each step halves the range; it needs sorted data
(on an unsorted list the "middle" says nothing about where the target is).

## 4. Testing

`python -m unittest discover -s . -t . -v` runs **106 tests** (full list in
`docs/test_results.txt`). Highlights, covering normal operation and edge cases:

| # | Case | Test |
|---|------|------|
| 1 | Book chosen and auto-assigned seats | `test_book_specific_and_auto_seats` |
| 2 | Booking IDs are unique | `test_booking_ids_are_unique` |
| 3 | A seat cannot be booked twice, state unchanged | `test_same_seat_cannot_be_booked_twice` |
| 4 | Seat 0 / beyond capacity / non-numeric | `test_invalid_seat_numbers_rejected` |
| 5 | Empty name, bad phone, bad priority | `test_invalid_customer_details_rejected` |
| 6 | Duplicate booking blocked, allowed after cancel | `test_duplicate_booking_blocked_until_cancelled` |
| 7 | Full system sends requests to the waiting list | `test_full_system_adds_to_waiting_list` |
| 8 | Released seat goes to first in line (FIFO) | `test_released_seat_goes_to_first_in_line` |
| 9 | Cancel with empty waiting list frees the seat | `test_cancel_with_empty_waiting_list_frees_seat` |
| 10 | Cancelling a waiting request | `test_cancelling_a_waiting_request` |
| 11 | VIP > Senior > Normal | `test_priority_customers_are_served_first_in_priority_order` |
| 12 | Fairness limit prevents starvation | `test_fairness_limit_prevents_starvation` |
| 13 | Cancel unknown / malformed ID | `test_cancel_nonexistent_booking` |
| 14 | Cancel twice | `test_cancel_twice_rejected` |
| 15 | Hash, linear, binary search agree; missing ID | `test_all_three_search_methods_agree`, `test_search_missing_and_bad_method` |
| 16 | History filter and sort (name / ID) | `test_history_for_customer_and_sorting` |
| 17 | Statistics | `test_statistics` |
| 18 | Undo: empty stack | `test_undo_with_nothing_to_undo` |
| 19 | Undo cancellation restores promoted customer's place | `test_undo_cancellation_returns_promoted_customer_to_front` |
| 20 | Undo everything returns to the start | `test_multi_level_undo_unwinds_everything` |
| 21 | 500 random operations keep all invariants | `test_random_operations_keep_system_consistent` |
| 22 | 8 threads race for one seat: exactly one wins | `test_two_threads_cannot_book_the_same_seat` |
| 23 | Save / load round trip | `test_save_and_load_round_trip` |
| 24 | Corrupt file backed up, not overwritten | `test_corrupt_json_is_backed_up_not_overwritten` |
| 25 | Inconsistent saved data rejected | `test_inconsistent_data_rejected` |
| 26 | Console: invalid menu choice / names never crash | `test_invalid_input_is_reported_not_fatal` |

Heap, queue, stack, searching, sorting and validators have their own tests
(`test_structures_and_algorithms.py`, `test_validators.py`).

## 5. Viva preparation

1. **Why a queue for the waiting list?** Fairness: the customer who has waited longest
   is served first (FIFO). A linked-list queue gives O(1) enqueue/dequeue; a list's
   `pop(0)` would be O(n).
2. **Stack vs queue?** Stack = Last-In-First-Out (newest leaves first, used for undo);
   queue = First-In-First-Out (oldest leaves first, used for the waiting list).
3. **Dictionary lookup complexity in Python?** O(1) average (hashing), O(n) worst case
   if many keys collide.
4. **Preventing duplicate seat bookings?** Each seat holds a status; a booking checks it and
   marks it `BOOKED` inside one locked method (`book_ticket`), after validating input. A
   second request for that seat raises `SeatUnavailableError`. A thread test proves it.
5. **Linear vs binary search?** Linear checks items one by one, O(n), works on any data.
   Binary repeatedly halves a sorted list, O(log n).
6. **Why not binary search on an unsorted list?** It decides which half to discard by
   comparing with the middle item; that only proves anything if the list is ordered.
   Here `_records` is always sorted by booking number.
7. **Which sort and why?** Merge sort: guaranteed O(n log n), stable (equal names keep
   booking order), simple to explain. Quick sort has an O(n^2) worst case; insertion
   sort is O(n^2).
8. **Stack for undo?** Each operation pushes a record describing how to reverse it; undo pops
   the newest one and applies the reverse, so changes are reversed in the opposite order
   they happened.
9. **Complexities of the main operations?** See section 3.
10. **Optimising for one million bookings?**
    * Auto seat: keep free seats in a min-heap or ordered set -> O(log s) instead of an O(s) scan.
    * Statistics: maintain counters instead of one O(n) pass.
    * Persistence: rewriting a whole JSON file on every change is O(n); use a database
      (indexed by booking ID and contact) or an append-only log with periodic snapshots.
    * History: store in a database, paginate, and index by customer.
    * Search by customer: a dictionary `contact -> bookings` (or DB index) instead of O(n).
    * Waiting list: priority tiers in a heap; cancelled entries removed lazily
      (O(log w)) rather than scanned out (O(w)).
    * Shard by event/show so each node holds a small seat map.
11. **Two simultaneous requests for the same seat?** In this program, a lock serialises
    all changes, so one request wins and the other gets `SeatUnavailableError`.
    In a real multi-server system: a database transaction with a unique constraint on
    `(show, seat)` (or `SELECT ... FOR UPDATE`), optimistic locking with a version
    number, or a short-lived seat *hold* with expiry (e.g. in Redis) while payment completes;
    plus idempotency keys so a retried request does not book twice.
12. **Limitations and improvements?**
    * One event/screening only; add a `show_id`.
    * Lock works inside one process only; use a database for several servers.
    * Whole file is rewritten on each save (it is flushed and `fsync`ed before the atomic swap).
    * Undo history is not saved between runs.
    * Waitlisted customers cannot ask for a particular seat or seat group; no
      payment, expiry of seat offers, or notifications.
    * A contact may hold at most 6 seats by default (configurable); groups cannot be split
      between confirmed seats and the waiting list, and cancelling is one seat at a time.
    * Customer search is by exact name or contact, not partial match.
    * Priority (VIP/Senior) is self-declared and there is no login: anyone with a booking ID can
      cancel it, and undo is global. A real system needs authentication and verified priority.
    * Two program instances on one data file are not coordinated (last writer wins).
    * Timestamps are local time without a timezone.
