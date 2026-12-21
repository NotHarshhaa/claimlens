"""Write the synthetic hero case to data/sample/CLM-2026-0142 (or a folder you name).

Run:  python scripts/make_sample.py [OUT_DIR]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.sample import generate  # noqa: E402

if __name__ == "__main__":
    print(f"wrote sample case to {generate(Path(sys.argv[1]) if len(sys.argv) > 1 else None)}")
