"""Generate the synthetic dataset and write or verify the manifest.

    python -m scripts.generate_data            # generate (skips if data matches manifest)
    python -m scripts.generate_data --force    # regenerate even if present
    python -m scripts.generate_data --seal     # (re)write data/MANIFEST.sha256 -- seal commit only
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from src import config
from src.data_generation.generator import Generator, manifest_lines


def manifest_matches() -> bool:
    if not config.MANIFEST_PATH.exists():
        return False
    try:
        current = manifest_lines(config.DATA_DIR)
    except FileNotFoundError:
        return False
    expected = config.MANIFEST_PATH.read_text().strip().splitlines()
    return current == expected


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--seal", action="store_true", help="write the manifest from the generated files")
    args = ap.parse_args(argv)

    if not args.force and not args.seal and manifest_matches():
        print("data already present and matches MANIFEST.sha256 -- nothing to do")
        return 0

    t0 = time.time()
    stats = Generator(config.SEED, config.TARGET_RECORDS).run(config.DATA_DIR)
    print(json.dumps(stats, indent=2))
    print(f"generated in {time.time() - t0:.1f}s")

    lines = manifest_lines(config.DATA_DIR)
    if args.seal:
        config.MANIFEST_PATH.write_text("\n".join(lines) + "\n")
        print(f"sealed: wrote {config.MANIFEST_PATH}")
        return 0
    if config.MANIFEST_PATH.exists():
        if lines != config.MANIFEST_PATH.read_text().strip().splitlines():
            print("ERROR: regenerated data does not match MANIFEST.sha256 "
                  "(check pinned numpy/pandas versions and the seed)", file=sys.stderr)
            return 1
        print("verified: regenerated data matches MANIFEST.sha256")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
