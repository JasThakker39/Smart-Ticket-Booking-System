"""Input validation. Every function returns the cleaned value or raises."""

import unicodedata

from .exceptions import InvalidSeatError, ValidationError
from .models import PRIORITY_LEVELS

DIGITS = "0123456789"
MAX_NAME_LENGTH = 50


# Zero-width (non-)joiners appear inside correctly spelled Indic and Persian names.
_JOINERS = ("\u200c", "\u200d")


def _is_name_char(ch: str) -> bool:
    """Letters in any script, combining marks (vowel signs, accents), joiners, ' . - and space."""
    return unicodedata.category(ch)[0] in "LM" or ch in " .'-" or ch in _JOINERS


def validate_name(name) -> str:
    """Letters/marks of any script, spaces and . ' - ; 2-50 characters; starts with a letter.

    The result is Unicode-normalised (NFC) so the same name always compares equal.
    """
    if not isinstance(name, str):
        raise ValidationError("Name must be text.")
    cleaned = " ".join(unicodedata.normalize("NFC", name).split())  # trim, collapse spaces
    if not cleaned:
        raise ValidationError("Name cannot be empty.")
    if len(cleaned) < 2 or len(cleaned) > MAX_NAME_LENGTH:
        raise ValidationError(f"Name must be 2-{MAX_NAME_LENGTH} characters long.")
    if unicodedata.category(cleaned[0])[0] != "L":
        raise ValidationError("Name must start with a letter.")
    for ch in cleaned:
        if not _is_name_char(ch):
            raise ValidationError("Name may contain only letters, spaces and . ' -")
    return cleaned


def validate_contact(contact) -> str:
    """Indian mobile number: 10 digits starting with 6-9.

    Spaces and dashes are removed, and a +91 or 91 country code is accepted.
    """
    if not isinstance(contact, str):
        raise ValidationError("Contact number must be text.")
    cleaned = contact.strip().replace(" ", "").replace("-", "")
    if cleaned.startswith("+91"):
        cleaned = cleaned[3:]
    elif len(cleaned) == 12 and cleaned.startswith("91"):
        cleaned = cleaned[2:]
    if not cleaned:
        raise ValidationError("Contact number cannot be empty.")
    if len(cleaned) != 10 or any(ch not in DIGITS for ch in cleaned):
        raise ValidationError("Contact number must be exactly 10 digits.")
    if cleaned[0] not in "6789":
        raise ValidationError("Mobile numbers start with 6, 7, 8 or 9.")
    return cleaned


def validate_seat_number(value, total_seats: int) -> int:
    """Accept an int or a numeric string within 1..total_seats."""
    if isinstance(value, bool):
        raise InvalidSeatError("Seat number must be a whole number.")
    if isinstance(value, str):
        text = value.strip()
        if not text or any(ch not in DIGITS for ch in text):
            raise InvalidSeatError("Seat number must be a whole number.")
        value = int(text)
    if not isinstance(value, int):
        raise InvalidSeatError("Seat number must be a whole number.")
    if value < 1 or value > total_seats:
        raise InvalidSeatError(f"Seat number must be between 1 and {total_seats}.")
    return value


def validate_booking_id(value) -> str:
    """Normalise to upper case and check the ``BK<digits>`` format."""
    if not isinstance(value, str):
        raise ValidationError("Booking ID must be text.")
    cleaned = value.strip().upper()
    if len(cleaned) < 3 or not cleaned.startswith("BK"):
        raise ValidationError("Invalid booking ID format (expected something like BK00001).")
    if any(ch not in DIGITS for ch in cleaned[2:]):
        raise ValidationError("Invalid booking ID format (expected something like BK00001).")
    return cleaned


def validate_priority(value) -> str:
    if not isinstance(value, str):
        raise ValidationError("Priority must be text.")
    cleaned = value.strip().upper()
    if cleaned not in PRIORITY_LEVELS:
        allowed = ", ".join(PRIORITY_LEVELS)
        raise ValidationError(f"Priority must be one of: {allowed}.")
    return cleaned


def validate_seat_count(value, max_count: int) -> int:
    """Number of seats in one booking: a whole number from 1 to ``max_count``."""
    if isinstance(value, bool):
        raise ValidationError("Number of seats must be a whole number.")
    if isinstance(value, str):
        text = value.strip()
        if not text or any(ch not in DIGITS for ch in text):
            raise ValidationError("Number of seats must be a whole number.")
        value = int(text)
    if not isinstance(value, int):
        raise ValidationError("Number of seats must be a whole number.")
    if value < 1 or value > max_count:
        raise ValidationError(f"Number of seats must be between 1 and {max_count} per request (the same limit applies to the waiting list).")
    return value
