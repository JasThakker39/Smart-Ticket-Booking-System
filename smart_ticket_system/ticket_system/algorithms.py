"""Manually implemented searching and sorting algorithms.

``sorted()``, ``list.sort()``, ``bisect`` and ``in`` are deliberately not
used for the work these functions do.
"""


def _identity(value):
    return value


def linear_search(items, predicate) -> int:
    """Return the index of the first item where ``predicate(item)`` is true, else -1.

    Time O(n), space O(1). Works on unsorted data.
    """
    for index in range(len(items)):
        if predicate(items[index]):
            return index
    return -1


def linear_search_all(items, predicate) -> list:
    """Return the indices of every matching item (empty list if none). O(n)."""
    matches = []
    for index in range(len(items)):
        if predicate(items[index]):
            matches.append(index)
    return matches


def binary_search(items, target, key=None) -> int:
    """Return the index of ``target`` in an ascending-sorted list, else -1.

    ``key`` maps an item to the value that the list is sorted by.
    Time O(log n), space O(1). The list MUST already be sorted by ``key``;
    on unsorted data the result is meaningless.
    """
    key = key or _identity
    low, high = 0, len(items) - 1
    while low <= high:
        mid = (low + high) // 2
        mid_key = key(items[mid])
        if mid_key == target:
            return mid
        if mid_key < target:
            low = mid + 1
        else:
            high = mid - 1
    return -1


def merge_sort(items, key=None, reverse=False) -> list:
    """Return a NEW sorted list using merge sort.

    * Time O(n log n) in best, average and worst case.
    * Space O(n) for the temporary lists.
    * Stable: items with equal keys keep their original relative order
      (also when ``reverse`` is true).
    """
    key = key or _identity
    data = list(items)
    if len(data) <= 1:
        return data
    middle = len(data) // 2
    left = merge_sort(data[:middle], key, reverse)
    right = merge_sort(data[middle:], key, reverse)
    return _merge(left, right, key, reverse)


def _merge(left, right, key, reverse):
    merged = []
    i = j = 0
    while i < len(left) and j < len(right):
        left_key, right_key = key(left[i]), key(right[j])
        take_left = left_key >= right_key if reverse else left_key <= right_key
        if take_left:
            merged.append(left[i])
            i += 1
        else:
            merged.append(right[j])
            j += 1
    while i < len(left):
        merged.append(left[i])
        i += 1
    while j < len(right):
        merged.append(right[j])
        j += 1
    return merged
