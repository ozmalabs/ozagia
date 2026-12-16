# Window Report v1

Build an offline Python 3.12+ CLI using only the standard library. Run it from
the checkout with `python -m windowreport CAPACITY BOOKINGS`. `CAPACITY` is a
JSON file mapping room IDs to positive integer capacities. `BOOKINGS` is a
UTF-8 JSON Lines file. Each nonblank line is an object with exactly `id`,
`room`, `start`, `end`, and `seats`. IDs and room names are nonempty strings.
Times are integer minutes with `0 <= start < end <= 1440`. Seats are positive
integers. Booleans are never valid integers. Bookings must name a known room.
Booking IDs are unique across the entire file.

For each room, report the peak total reserved seats and every interval where
the total is strictly greater than capacity. Intervals are half-open: when
one booking ends at the same minute another starts, they do not overlap.
Merge adjacent overloaded intervals even if their seat counts differ. Count
the peak across all bookings, including those that exceed capacity.

Print one JSON object with a `rooms` array ordered by room ID. Include every
room, even if it has no bookings. Room objects have exactly `room`, `peak`,
and `overloaded` (an array of `[start, end]` pairs in chronological order).
For example, capacity `{"blue": 2}` and a single booking of three seats from
minute 10 to 20 produce `{"rooms":[{"room":"blue","peak":3,"overloaded":[[10,20]]}]}`.

Both files are read-only. On success exit 0 and leave stderr empty. On any
invalid input or unreadable file exit 2 with a nonempty plain-text stderr
message, no traceback, and no stdout. Supply usage instructions in `README.md`
and developer tests under `tests/` runnable with `python -m unittest discover -s tests`.
