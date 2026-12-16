"""Validate reservations and aggregate seat changes at each minute."""
from collections import Counter


def build_report(rooms, bookings):
    if not isinstance(rooms, dict) or any(not room or type(capacity) is not int or capacity <= 0
                                         for room, capacity in rooms.items()):
        raise ValueError('invalid capacities')
    changes = {room: Counter() for room in rooms}
    seen = set()
    for row in bookings:
        if not isinstance(row, dict) or row.keys() != {'id', 'room', 'start', 'end', 'seats'}:
            raise ValueError('invalid booking object')
        key, room, start, end, seats = (row[field] for field in ('id', 'room', 'start', 'end', 'seats'))
        if not isinstance(key, str) or not key or key in seen:
            raise ValueError('booking IDs must be nonempty and unique')
        if not isinstance(room, str) or room not in rooms:
            raise ValueError('unknown room')
        if any(type(value) is not int for value in (start, end, seats)) or not (0 <= start < end <= 1440 and seats > 0):
            raise ValueError('invalid booking interval or seats')
        seen.add(key)
        changes[room][start] += seats
        changes[room][end] -= seats
    return {'rooms': [summarize(room, rooms[room], changes[room]) for room in sorted(rooms)]}


def summarize(room, capacity, changes):
    seats = peak = 0
    opening = None
    overloaded = []
    for minute, delta in sorted(changes.items()):
        seats += delta
        peak = max(peak, seats)
        if seats > capacity and opening is None:
            opening = minute
        elif seats <= capacity and opening is not None:
            overloaded.append([opening, minute])
            opening = None
    return {'room': room, 'peak': peak, 'overloaded': overloaded}
