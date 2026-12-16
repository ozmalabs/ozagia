"""Public smoke check for a malformed row shown to the repair worker."""
import argparse
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('row', nargs='?', default='v,1,A,extra', choices=('v,1,A,extra', 'v,+1,A'))
    invalid_row = parser.parse_args().row
    with TemporaryDirectory() as directory:
        options = Path(directory) / 'options.json'
        ballots = Path(directory) / 'ballots.csv'
        options.write_text('["A", "B"]', encoding='utf-8')
        for row, expected in (('v,1,A', 0), (invalid_row, 2)):
            ballots.write_text(f'voter,rank,option\n{row}\n', encoding='utf-8')
            result = subprocess.run([sys.executable, '-B', '-m', 'ballotreport', str(options), str(ballots)],
                                    capture_output=True, text=True, timeout=5)
            if result.returncode != expected:
                print(f'{row!r}: expected exit {expected}, got {result.returncode}.')
                return 1
    print(f'Valid row accepted; {invalid_row!r} rejected.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
