"""Start only the guarded browser fixture backend for interactive debugging."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from run_itinerary_browser import main


if __name__ == "__main__":
    raise SystemExit(main(serve_only=True))
