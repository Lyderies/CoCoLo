#!/usr/bin/env python3
"""Record digests after release builds (and signing), without installing anything."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from setup_wizard.terminal_release import catalogue  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('source_commit')
    args = parser.parse_args()
    result = catalogue(args.directory, args.source_commit)
    # Candidate only; owner reviews and commits this file into packages/terminal/catalogue.json.
    (args.directory / 'catalogue.candidate.json').write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')


if __name__ == '__main__':
    main()
