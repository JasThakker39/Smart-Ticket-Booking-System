"""Tests for the hand-written data structures and algorithms."""

import random
import unittest

from ticket_system.algorithms import binary_search, linear_search, linear_search_all, merge_sort
from ticket_system.data_structures import MinHeap, Queue, Stack


class StackTests(unittest.TestCase):
    def test_stack_is_last_in_first_out(self):
        """Stack pops items in reverse order of pushing."""
        stack = Stack()
        for value in (1, 2, 3):
            stack.push(value)
        self.assertEqual([stack.pop(), stack.pop(), stack.pop()], [3, 2, 1])

    def test_stack_empty_pop_and_peek_raise(self):
        """Popping or peeking an empty stack raises IndexError."""
        stack = Stack()
        self.assertTrue(stack.is_empty())
        with self.assertRaises(IndexError):
            stack.pop()
        with self.assertRaises(IndexError):
            stack.peek()


class QueueTests(unittest.TestCase):
    def test_queue_is_first_in_first_out(self):
        """Queue returns items in arrival order."""
        queue = Queue()
        for value in "abc":
            queue.enqueue(value)
        self.assertEqual(len(queue), 3)
        self.assertEqual([queue.dequeue(), queue.dequeue(), queue.dequeue()], ["a", "b", "c"])
        self.assertTrue(queue.is_empty())

    def test_queue_empty_dequeue_raises_and_reusable(self):
        """Dequeue on empty raises; the queue still works after being emptied."""
        queue = Queue()
        with self.assertRaises(IndexError):
            queue.dequeue()
        queue.enqueue(1)
        queue.dequeue()
        queue.enqueue(2)  # tail pointer must have been reset correctly
        self.assertEqual(queue.to_list(), [2])

    def test_queue_remove_head_middle_tail(self):
        """remove() works for head, middle and tail nodes and keeps the tail valid."""
        queue = Queue()
        for value in range(5):
            queue.enqueue(value)
        self.assertEqual(queue.remove(lambda v: v == 0), 0)
        self.assertEqual(queue.remove(lambda v: v == 2), 2)
        self.assertEqual(queue.remove(lambda v: v == 4), 4)
        self.assertIsNone(queue.remove(lambda v: v == 99))
        queue.enqueue(7)
        self.assertEqual(queue.to_list(), [1, 3, 7])

    def test_queue_insert_sorted_restores_position(self):
        """insert_sorted puts a value back at its ordered place (front, middle, end)."""
        queue = Queue()
        for value in (2, 4, 6):
            queue.enqueue(value)
        queue.insert_sorted(1, key=lambda v: v)
        queue.insert_sorted(5, key=lambda v: v)
        queue.insert_sorted(9, key=lambda v: v)
        self.assertEqual(queue.to_list(), [1, 2, 4, 5, 6, 9])
        queue.enqueue(10)  # tail must point at the last node
        self.assertEqual(queue.to_list()[-1], 10)


class HeapTests(unittest.TestCase):
    def test_heap_pops_in_ascending_order(self):
        """Random pushes always come out sorted."""
        rng = random.Random(1)
        values = [rng.randint(0, 1000) for _ in range(200)]
        heap = MinHeap()
        for value in values:
            heap.push(value)
        popped = [heap.pop() for _ in range(len(values))]
        self.assertEqual(popped, merge_sort(values))

    def test_heap_remove_keeps_heap_valid(self):
        """Removing an arbitrary item leaves a valid heap."""
        heap = MinHeap()
        for value in (5, 3, 8, 1, 9, 2, 7):
            heap.push(value)
        self.assertEqual(heap.remove(lambda v: v == 3), 3)
        self.assertIsNone(heap.remove(lambda v: v == 42))
        self.assertEqual(heap.to_sorted_list(), [1, 2, 5, 7, 8, 9])
        self.assertEqual(len(heap), 6)  # to_sorted_list must not consume the heap

    def test_heap_empty_raises(self):
        """pop/peek on an empty heap raise IndexError."""
        heap = MinHeap()
        with self.assertRaises(IndexError):
            heap.pop()
        with self.assertRaises(IndexError):
            heap.peek()


class SearchTests(unittest.TestCase):
    def test_linear_search_found_missing_and_all(self):
        """Linear search returns first index, -1 when absent, and all matches."""
        data = [4, 7, 4, 9]
        self.assertEqual(linear_search(data, lambda x: x == 4), 0)
        self.assertEqual(linear_search(data, lambda x: x == 5), -1)
        self.assertEqual(linear_search_all(data, lambda x: x == 4), [0, 2])
        self.assertEqual(linear_search([], lambda x: True), -1)

    def test_binary_search_finds_every_element_and_misses(self):
        """Binary search finds each element of a sorted list and rejects absent values."""
        data = [1, 3, 5, 7, 9, 11, 13]
        for index, value in enumerate(data):
            self.assertEqual(binary_search(data, value), index)
        for absent in (0, 2, 14):
            self.assertEqual(binary_search(data, absent), -1)
        self.assertEqual(binary_search([], 1), -1)

    def test_binary_search_with_key(self):
        """Binary search can search by a key function."""
        data = [(1, "a"), (4, "b"), (6, "c")]
        self.assertEqual(binary_search(data, 4, key=lambda t: t[0]), 1)


class SortTests(unittest.TestCase):
    def test_merge_sort_matches_builtin_on_random_data(self):
        """Merge sort agrees with Python's sorted() on many random lists."""
        rng = random.Random(7)
        for size in (0, 1, 2, 3, 10, 101):
            data = [rng.randint(-50, 50) for _ in range(size)]
            self.assertEqual(merge_sort(data), sorted(data))
            self.assertEqual(merge_sort(data, reverse=True), sorted(data, reverse=True))

    def test_merge_sort_is_stable_and_does_not_mutate_input(self):
        """Equal keys keep original order (also in reverse) and the input is untouched."""
        data = [("b", 1), ("a", 1), ("c", 0), ("d", 1)]
        original = list(data)
        self.assertEqual(merge_sort(data, key=lambda t: t[1]),
                         [("c", 0), ("b", 1), ("a", 1), ("d", 1)])
        self.assertEqual(merge_sort(data, key=lambda t: t[1], reverse=True),
                         [("b", 1), ("a", 1), ("d", 1), ("c", 0)])
        self.assertEqual(data, original)


if __name__ == "__main__":
    unittest.main()
