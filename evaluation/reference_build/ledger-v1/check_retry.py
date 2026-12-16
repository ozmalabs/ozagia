"""Public check that an identical transfer retry does not spend twice."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    transfer = dict(id='payment', source='cash', target='savings', amount=4)
    opening = dict(cash=12, savings=0)
    expected = dict(balances=dict(cash=8, savings=4), applied=['payment'])
    with TemporaryDirectory() as directory:
        manifest = Path(directory) / 'ledger.json'
        for transfers in ([transfer], [transfer, transfer]):
            manifest.write_text(json.dumps(dict(opening=opening, transfers=transfers)), encoding='utf-8')
            result = subprocess.run([sys.executable, '-B', '-m', 'ledger', str(manifest)],
                                    capture_output=True, text=True, timeout=5)
            try:
                actual = json.loads(result.stdout)
            except ValueError:
                actual = None
            if result.returncode != 0 or actual != expected:
                print(f'{len(transfers)} copies of payment: expected {expected}, got exit '
                      f'{result.returncode} and {result.stdout.strip()!r}.')
                return 1
    print('An identical retry leaves the same balances and applied IDs as one transfer.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
