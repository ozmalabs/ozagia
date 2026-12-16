# Course Enrollment v1

Build an offline Python 3.12+ standard-library CLI for allocating course seats.
Run `python -m enrollment CATALOG REQUESTS COMMAND` from the project root.
`CATALOG` and `REQUESTS` are paths to UTF-8 JSON files, not inline JSON.
Use the same allocation logic for the `allocate` and `student ID` commands.

## Inputs

The catalog is an array of objects with exactly `id`, `seats`, `requires`,
and `slots`. IDs are nonempty case-sensitive strings and unique within the
catalog. `seats` is a nonnegative integer (booleans are invalid). `requires`
is an array of distinct catalog IDs, representing prerequisites; the entire
graph must be acyclic. `slots` is an array of distinct nonempty strings; two
courses conflict when their slot arrays share a string. Empty arrays are valid.

Requests are an array of objects with exactly `id`, `completed`, and `choices`.
Student IDs are nonempty case-sensitive strings and unique within the file.
`completed` and `choices` are arrays of distinct catalog IDs; they must not
overlap. Completion records are supplied facts, and enrolling in a course
does not count as completing it. Choice order expresses preference.

## Allocation and output

Process one choice per student per round: first all first choices, then all
second choices, and so on. Within each round visit students by ascending ID,
regardless of input order. For each choice check, in order:

1. Every direct prerequisite must be in the student's `completed` list, or
   the decision is `prerequisite`.
2. No slot may overlap an earlier enrolled course for that student, or the
   decision is `conflict`.
3. A seat must remain, or the decision is `full`.
4. Otherwise enroll the student, consume one seat, and record `enrolled`.

`allocate` returns `{"students": [...], "remaining": {...}}`. Include every
student sorted by ID, with exactly `id` and `decisions`. Decisions are objects
with exactly `course` and `status`, in the student's original choice order.
`remaining` maps every course ID to its remaining seats. `student ID` returns
that student's object from the same allocation. An unknown student is an error.

Example: with catalog `[{"id":"X","seats":1,"requires":[],"slots":[]}]`
and requests `[{"id":"b","completed":[],"choices":["X"]},{"id":"a","completed":[],"choices":["X"]}]`,
`python -m enrollment catalog.json requests.json student b` prints
`{"id":"b","decisions":[{"course":"X","status":"full"}]}`.

Validate both files completely before producing output, including unused
catalog entries. Success exits 0 with one JSON object on stdout and empty
stderr. Invalid input, unreadable files, or invalid CLI arguments exit 2 with
plain-text stderr, no traceback, and empty stdout. Do not modify either file.
Supply a usage README and tests runnable with `python -m unittest discover -s tests`.
