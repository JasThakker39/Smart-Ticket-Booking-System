"""JSON file persistence (data management layer).

Saving is atomic: the data is written to a temporary file in the same
folder and then moved over the real file with ``os.replace``. A crash in
the middle of a save therefore cannot leave a half-written data file.
"""

import json
import os
import tempfile

from .booking_manager import DEFAULT_SEATS, BookingManager
from .exceptions import StorageError


class JsonStore:
    """Reads and writes a ``BookingManager`` to one JSON file."""

    def __init__(self, path):
        self.path = os.fspath(path)

    def exists(self) -> bool:
        return os.path.isfile(self.path)

    def save(self, manager: BookingManager):
        data = manager.to_dict()
        folder = os.path.dirname(os.path.abspath(self.path))
        temp_path = None
        try:
            os.makedirs(folder, exist_ok=True)
            handle, temp_path = tempfile.mkstemp(dir=folder, prefix=".bookings-", suffix=".tmp")
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                json.dump(data, file, indent=2)
                file.flush()
                os.fsync(file.fileno())  # data is on disk before the file is swapped in
            os.replace(temp_path, self.path)
            temp_path = None
        except (OSError, TypeError, ValueError) as error:
            raise StorageError(f"Could not save data to {self.path}: {error}") from error
        finally:
            if temp_path is not None and os.path.exists(temp_path):
                os.remove(temp_path)

    def load(self, clock=None) -> BookingManager:
        """Load the saved system. Raises ``StorageError`` if missing or corrupt."""
        try:
            with open(self.path, "r", encoding="utf-8") as file:
                data = json.load(file)
        except FileNotFoundError as error:
            raise StorageError(f"No saved data found at {self.path}.") from error
        except json.JSONDecodeError as error:
            raise StorageError(f"Data file {self.path} is not valid JSON: {error}") from error
        except RecursionError as error:
            raise StorageError(f"Data file {self.path} is nested too deeply.") from error
        except (OSError, UnicodeDecodeError) as error:
            raise StorageError(f"Could not read {self.path}: {error}") from error
        return BookingManager.from_dict(data, clock=clock)

    def load_or_create(self, total_seats=DEFAULT_SEATS, clock=None):
        """Return ``(manager, message)``.

        * file missing  -> new empty system
        * file corrupt  -> file renamed to ``<name>.corrupt`` and a new system
          started, so a damaged file is never silently overwritten
        """
        if not self.exists():
            return (BookingManager(total_seats, clock=clock),
                    f"No saved data found - started a new system with {total_seats} seats.")
        try:
            manager = self.load(clock=clock)
        except StorageError as error:
            backup = self.path + ".corrupt"
            try:
                os.replace(self.path, backup)
                where = f"The damaged file was kept as {backup}."
            except OSError:
                where = "The damaged file could not be backed up."
            return (BookingManager(total_seats, clock=clock),
                    f"Warning: {error} {where} Started a new system with {total_seats} seats.")
        return manager, f"Loaded saved data from {self.path}."
