"""Validate enrollment inputs and allocate seats in preference rounds."""
from graphlib import TopologicalSorter


def indexed(rows, fields):
    if not isinstance(rows, list):
        raise ValueError('expected an array')
    result = {}
    for row in rows:
        if not isinstance(row, dict) or row.keys() != fields:
            raise ValueError('invalid object fields')
        key = row['id']
        if not isinstance(key, str) or not key or key in result:
            raise ValueError('invalid or duplicate ID')
        result[key] = row
    return result


def distinct_strings(values):
    if (not isinstance(values, list) or any(not isinstance(value, str) or not value for value in values)
            or len(set(values)) != len(values)):
        raise ValueError('expected distinct nonempty strings')
    return set(values)


def allocate(catalog, requests):
    courses = indexed(catalog, {'id', 'seats', 'requires', 'slots'})
    students = indexed(requests, {'id', 'completed', 'choices'})
    remaining, prerequisites, slots = {}, {}, {}
    for key, course in courses.items():
        seats = course['seats']
        if type(seats) is not int or seats < 0:
            raise ValueError('invalid seat count')
        remaining[key] = seats
        prerequisites[key] = distinct_strings(course['requires'])
        slots[key] = distinct_strings(course['slots'])
        if prerequisites[key] - courses.keys():
            raise ValueError('unknown prerequisite')
    tuple(TopologicalSorter(prerequisites).static_order())

    completed = {}
    for key, student in students.items():
        completed[key] = distinct_strings(student['completed'])
        choices = distinct_strings(student['choices'])
        if (completed[key] | choices) - courses.keys() or completed[key] & choices:
            raise ValueError('invalid completion or request')

    order = sorted(students)
    decisions = {key: [] for key in order}
    reserved_slots = {key: set() for key in order}
    rounds = max((len(row['choices']) for row in students.values()), default=0)
    for index in range(rounds):
        for key in order:
            choices = students[key]['choices']
            if index >= len(choices):
                continue
            course = choices[index]
            if prerequisites[course] - completed[key]:
                status = 'prerequisite'
            elif slots[course] & reserved_slots[key]:
                status = 'conflict'
            elif not remaining[course]:
                status = 'full'
            else:
                status = 'enrolled'
                remaining[course] -= 1
                reserved_slots[key].update(slots[course])
            decisions[key].append(dict(course=course, status=status))
    return {'students': [dict(id=key, decisions=decisions[key]) for key in order], 'remaining': remaining}
