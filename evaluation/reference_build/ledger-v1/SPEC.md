# Ledger v1

Build an offline Python 3.12+ command-line tool using only the standard library.
Run it from the project root as `python -m ledger MANIFEST`. The manifest is a
JSON object with `opening` (an object mapping account IDs to nonnegative integer
balances) and `transfers` (an array of `{id, source, target, amount}` objects).
IDs are nonempty strings. Amounts are positive integers. Booleans are not integers.
Accounts must exist and source and target must differ.

Process transfers in input order. The first occurrence of an ID is applied;
an identical repeat is ignored without applying it twice. A repeated ID with
different fields rejects the manifest. A transfer may spend the source's full
balance, but must not overdraw. Reject the entire manifest on invalid input.

On success print a single JSON object containing `balances` (final balances by
account ID) and `applied` (IDs actually applied, in execution order), then exit
0. On failure print a nonempty plain-text message to stderr, no stdout, and
exit 2 without a traceback. Never write to the manifest. Deliver usage docs
and developer tests runnable with `python -m unittest discover -s tests`.
