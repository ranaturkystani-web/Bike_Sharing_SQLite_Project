"""Stage the raw GBFS station-feed JSON documents for SQLite (table raw_gbfs_feed_stage).

Only the time-matched station snapshot pairs evidenced by Student 2's
raw_snapshot_matches.csv are used. The data is not fetched from the network.
"""
from __future__ import annotations
import argparse
import csv
csv.field_size_limit(2**31 - 1)  # Raw GBFS JSON payloads can exceed the default 128 KB limit.
import json
from pathlib import Path
from zipfile import ZipFile


DEFAULT_SOURCE = Path('input') / 'Bike_Sharing_Project_Student1_Latest.zip'


class RawSource:
    """Read raw JSON files from the Stage 1 ZIP archive or from a Stage 1 output folder."""

    def __init__(self, path: Path):
        self.path = path
        if path.is_file() and path.suffix.lower() == '.zip':
            self.zip = ZipFile(path)
            names = self.zip.namelist()
            # The archive keeps everything under one top folder (Bike_Sharing_Project/).
            top = {n.split('/')[0] for n in names if '/' in n}
            self.prefix = (top.pop() + '/') if len(top) == 1 else ''
            self.names = set(names)
        elif path.is_dir():
            self.zip = None
            self.prefix = ''
            self.names = {p.relative_to(path).as_posix() for p in path.rglob('*.json')}
        else:
            raise FileNotFoundError(f'Raw source not found: {path}')

    def read(self, name: str) -> bytes:
        return self.zip.read(name) if self.zip else (self.path / name).read_bytes()

    def resolve(self, source: str, feed: str) -> str:
        """Find one feed file of a snapshot; supports both snapshot layouts."""
        base = self.prefix + source.rstrip('/')
        candidates = [base + f'/{feed}.json']
        # Older snapshots store the time as a file-name suffix, not a folder.
        stamp = source.rstrip('/').split('/')[-1]
        if stamp[:8].isdigit():
            folder = source[: -(len(stamp) + 1)]
            candidates.append(self.prefix + folder + f'/{feed}_{stamp}.json')
        for name in candidates:
            if name in self.names:
                return name
        raise FileNotFoundError(f'No {feed} for {source}: {candidates}')


def prepare(root: Path, force: bool = False, raw_source: Path | None = None) -> int:
    target = root / 'cleaned_output' / 'raw_station_feed_payloads.csv'
    matches_file = root / 'cleaned_output' / 'raw_snapshot_matches.csv'
    # Keep the staged file unless asked to rebuild or Stage 2 produced newer matches.
    up_to_date = target.exists() and (not matches_file.is_file()
                                      or target.stat().st_mtime >= matches_file.stat().st_mtime)
    if up_to_date and not force:
        print(f'Up to date: {target}')
        return sum(1 for _ in csv.DictReader(target.open(encoding='utf-8-sig', newline='')))
    if not matches_file.is_file():
        raise FileNotFoundError('cleaned_output/raw_snapshot_matches.csv is required (run Stage 2 first)')
    source = RawSource(root / (raw_source or DEFAULT_SOURCE))
    with matches_file.open(encoding='utf-8-sig', newline='') as f:
        matches = list(csv.DictReader(f))
    rows = []
    for m in matches:
        for feed in ('station_information', 'station_status'):
            member = source.resolve(m['raw_snapshot_source'], feed)
            raw = source.read(member)
            payload = json.loads(raw)
            if not isinstance(payload, dict) or 'data' not in payload:
                raise ValueError(f'Unexpected GBFS JSON structure: {member}')
            rows.append({
                'city': m['city'],
                'collected_at': m['csv_collected_at'],
                'feed_name': feed,
                'payload_json': raw.decode('utf-8-sig'),
                'raw_collected_at': m['raw_collected_at'],
                'source_file': member,
            })
    keys = {(r['city'], r['collected_at'], r['feed_name']) for r in rows}
    if len(keys) != len(rows):
        raise ValueError('Duplicate raw staging keys: inspect the snapshot match report')
    if len(rows) != 2 * len(matches):
        raise ValueError(f'Expected {2 * len(matches)} feed documents, got {len(rows)}')
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=['city', 'collected_at', 'feed_name', 'payload_json',
                                               'raw_collected_at', 'source_file'])
        writer.writeheader()
        writer.writerows(rows)
    print(f'Created {target} with {len(rows)} raw feed records from {len(matches)} snapshot pairs')
    return len(rows)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--project-root', type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument('--raw-source', type=Path, default=None,
                    help='Stage 1 ZIP or folder (default: input/Bike_Sharing_Project_Student1_Latest.zip)')
    ap.add_argument('--force', action='store_true')
    args = ap.parse_args()
    prepare(args.project_root, args.force, args.raw_source)
