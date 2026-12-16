"""Tests for input validation."""

import unicodedata
import unittest

from ticket_system.exceptions import InvalidSeatError, ValidationError
from ticket_system.validators import (
    validate_booking_id,
    validate_contact,
    validate_name,
    validate_priority,
    validate_seat_number,
)


class ValidatorTests(unittest.TestCase):
    def test_name_is_cleaned(self):
        """Extra spaces are collapsed; apostrophes, dots and hyphens are allowed."""
        self.assertEqual(validate_name("  Mary   O'Neil-Smith Jr. "), "Mary O'Neil-Smith Jr.")

    def test_names_in_indian_scripts_and_accents_are_accepted(self):
        """Combining vowel signs and accents are letters-with-marks, not errors."""
        for name in ("सुनील शर्मा", "அருண் குமார்", "অনিন্দ্য সেন", "ಕಾವ್ಯ ಶೆಟ್ಟಿ", "ഹരി നായർ",
                     "José Núñez", "Ali\u0301ce Roy"):
            self.assertEqual(validate_name(name), unicodedata.normalize("NFC", name))
        self.assertEqual(validate_name("Ali\u0301ce"), "Al\u00edce")  # stored in NFC form

    def test_marks_digits_and_symbols_still_rejected_in_names(self):
        for bad in ("\u0301abc", "ा सुनील", "सुनील 2", "सुनील!", "Anna\u0663", "Bob\U0001F600"):
            with self.assertRaises(ValidationError, msg=repr(bad)):
                validate_name(bad)

    def test_bad_names_rejected(self):
        """Empty, too short, digits, symbols, leading punctuation and non-text are rejected."""
        for bad in ("", "   ", "A", "R2D2", "Bob!", "-Anna", "x" * 51, None, 42):
            with self.assertRaises(ValidationError, msg=repr(bad)):
                validate_name(bad)

    def test_contact_normalised(self):
        """Spaces, dashes and +91 prefix are accepted and removed."""
        self.assertEqual(validate_contact("98765 43210"), "9876543210")
        self.assertEqual(validate_contact("+91-9876543210"), "9876543210")

    def test_country_code_without_plus_is_accepted(self):
        self.assertEqual(validate_contact("919876543210"), "9876543210")
        self.assertEqual(validate_contact("91 98765 43210"), "9876543210")

    def test_only_valid_mobile_prefixes_accepted(self):
        for ok in ("6000000000", "7123456789", "8999999999", "9876543210"):
            self.assertEqual(validate_contact(ok), ok)
        for bad in ("1234567890", "5000000000", "5999999999", "0123456789"):
            with self.assertRaises(ValidationError, msg=bad):
                validate_contact(bad)
        with self.assertRaises(ValidationError):
            validate_contact("\u096f\u096e" * 5)  # Devanagari digits

    def test_bad_contacts_rejected(self):
        """Wrong length, letters, leading zero, empty and non-text are rejected."""
        for bad in ("12345", "98765abcde", "0123456789", "", "98765432101", None):
            with self.assertRaises(ValidationError, msg=repr(bad)):
                validate_contact(bad)

    def test_seat_number_validation(self):
        """Numeric strings and ints in range pass; everything else raises InvalidSeatError."""
        self.assertEqual(validate_seat_number("7", 10), 7)
        self.assertEqual(validate_seat_number(10, 10), 10)
        for bad in (0, 11, -1, "abc", "1.5", "", True, 2.5, None):
            with self.assertRaises(InvalidSeatError, msg=repr(bad)):
                validate_seat_number(bad, 10)

    def test_booking_id_validation(self):
        """IDs are upper-cased; wrong formats are rejected."""
        self.assertEqual(validate_booking_id(" bk00012 "), "BK00012")
        for bad in ("", "BK", "XX00001", "BK12a", "12", None):
            with self.assertRaises(ValidationError, msg=repr(bad)):
                validate_booking_id(bad)

    def test_priority_validation(self):
        """Priority is case-insensitive and limited to the known levels."""
        self.assertEqual(validate_priority("vip"), "VIP")
        with self.assertRaises(ValidationError):
            validate_priority("GOLD")


if __name__ == "__main__":
    unittest.main()
