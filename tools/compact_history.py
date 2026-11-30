"""CLI entry point kept under tools/ for discoverability."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.history import main


if __name__ == "__main__":
    main()
