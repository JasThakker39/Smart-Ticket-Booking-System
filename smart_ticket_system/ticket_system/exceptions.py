"""Custom exceptions for the Smart Ticket Booking System.

A single base class lets the user-interface layer catch every expected
error with one ``except TicketSystemError`` while still allowing the
booking logic to raise precise, descriptive errors.
"""


class TicketSystemError(Exception):
    """Base class for all expected, user-facing errors."""


class ValidationError(TicketSystemError):
    """Raised when user input is malformed (empty name, bad phone, ...)."""


class InvalidSeatError(ValidationError):
    """Raised when a seat number is not a number or is out of range."""


class SeatUnavailableError(TicketSystemError):
    """Raised when the requested seat is already booked."""


class DuplicateBookingError(TicketSystemError):
    """Raised when a customer already holds the maximum active bookings."""


class BookingNotFoundError(TicketSystemError):
    """Raised when a booking ID does not exist."""


class AlreadyCancelledError(TicketSystemError):
    """Raised when cancelling a booking that is already cancelled."""


class NothingToUndoError(TicketSystemError):
    """Raised when the undo stack is empty."""


class StorageError(TicketSystemError):
    """Raised when saved data cannot be read, written or is inconsistent."""
