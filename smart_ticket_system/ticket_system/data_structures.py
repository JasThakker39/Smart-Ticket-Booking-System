"""Hand-written data structures used by the booking system.

* ``Stack``   - LIFO, backs the undo feature.
* ``Queue``   - singly linked list, FIFO, backs the normal waiting list.
* ``MinHeap`` - array-based binary heap, backs the priority waiting list.

Nothing here imports ``collections.deque`` or ``heapq`` on purpose: the
assignment asks for the structures to be understood, so they are built
from lists and nodes.
"""


class Stack:
    """Last-In-First-Out stack on top of a Python list (dynamic array).

    push / pop / peek are O(1) (push is amortised O(1)).
    """

    def __init__(self):
        self._items = []

    def push(self, item):
        self._items.append(item)

    def pop(self):
        if not self._items:
            raise IndexError("pop from empty stack")
        return self._items.pop()

    def peek(self):
        if not self._items:
            raise IndexError("peek at empty stack")
        return self._items[-1]

    def is_empty(self) -> bool:
        return not self._items

    def clear(self):
        self._items = []

    def __len__(self):
        return len(self._items)


class _Node:
    __slots__ = ("value", "next")

    def __init__(self, value):
        self.value = value
        self.next = None


class Queue:
    """First-In-First-Out queue implemented as a singly linked list.

    Keeping both ``head`` and ``tail`` pointers makes enqueue and dequeue
    O(1). A plain Python list would make dequeue O(n).

    Two extra operations support cancellation and undo of waiting requests:
    ``remove`` (O(n)) and ``insert_sorted`` (O(n)).
    """

    def __init__(self):
        self._head = None
        self._tail = None
        self._size = 0

    def enqueue(self, value):
        node = _Node(value)
        if self._tail is None:
            self._head = self._tail = node
        else:
            self._tail.next = node
            self._tail = node
        self._size += 1

    def dequeue(self):
        if self._head is None:
            raise IndexError("dequeue from empty queue")
        node = self._head
        self._head = node.next
        if self._head is None:
            self._tail = None
        self._size -= 1
        return node.value

    def peek(self):
        if self._head is None:
            raise IndexError("peek at empty queue")
        return self._head.value

    def remove(self, predicate):
        """Remove and return the first value for which ``predicate`` is true.

        Returns ``None`` when nothing matches.
        """
        prev, cur = None, self._head
        while cur is not None:
            if predicate(cur.value):
                if prev is None:
                    self._head = cur.next
                else:
                    prev.next = cur.next
                if cur is self._tail:
                    self._tail = prev
                self._size -= 1
                return cur.value
            prev, cur = cur, cur.next
        return None

    def insert_sorted(self, value, key):
        """Insert ``value`` so the queue stays ordered by ascending ``key``.

        Used to put a request back at its original position (undo / restore).
        Equal keys keep arrival order (new value goes after existing equals).
        """
        new_key = key(value)
        prev, cur = None, self._head
        while cur is not None and key(cur.value) <= new_key:
            prev, cur = cur, cur.next
        node = _Node(value)
        node.next = cur
        if prev is None:
            self._head = node
        else:
            prev.next = node
        if cur is None:
            self._tail = node
        self._size += 1

    def is_empty(self) -> bool:
        return self._size == 0

    def to_list(self) -> list:
        return list(self)

    def __iter__(self):
        cur = self._head
        while cur is not None:
            yield cur.value
            cur = cur.next

    def __len__(self):
        return self._size


class MinHeap:
    """Binary min-heap stored in a list.

    Items must be comparable (the booking system stores tuples of
    ``(priority_level, arrival_number, booking_id)``). The smallest item
    is always at index 0.

    push / pop: O(log n). peek: O(1). remove(predicate): O(n).
    """

    def __init__(self):
        self._data = []

    # ---- public API ---------------------------------------------------
    def push(self, item):
        self._data.append(item)
        self._sift_up(len(self._data) - 1)

    def pop(self):
        if not self._data:
            raise IndexError("pop from empty heap")
        self._swap(0, len(self._data) - 1)
        smallest = self._data.pop()
        if self._data:
            self._sift_down(0)
        return smallest

    def peek(self):
        if not self._data:
            raise IndexError("peek at empty heap")
        return self._data[0]

    def remove(self, predicate):
        """Remove and return the first item matching ``predicate`` (or None)."""
        for index, item in enumerate(self._data):
            if predicate(item):
                last = self._data.pop()
                if index < len(self._data):
                    self._data[index] = last
                    self._sift_up(index)
                    self._sift_down(index)
                return item
        return None

    def to_sorted_list(self) -> list:
        """Return all items smallest-first without changing this heap (O(n log n))."""
        clone = MinHeap()
        clone._data = list(self._data)
        ordered = []
        while len(clone):
            ordered.append(clone.pop())
        return ordered

    def is_empty(self) -> bool:
        return not self._data

    def __len__(self):
        return len(self._data)

    # ---- internals ----------------------------------------------------
    def _swap(self, i, j):
        self._data[i], self._data[j] = self._data[j], self._data[i]

    def _sift_up(self, index):
        while index > 0:
            parent = (index - 1) // 2
            if self._data[index] < self._data[parent]:
                self._swap(index, parent)
                index = parent
            else:
                break

    def _sift_down(self, index):
        size = len(self._data)
        while True:
            left, right = 2 * index + 1, 2 * index + 2
            smallest = index
            if left < size and self._data[left] < self._data[smallest]:
                smallest = left
            if right < size and self._data[right] < self._data[smallest]:
                smallest = right
            if smallest == index:
                break
            self._swap(index, smallest)
            index = smallest
