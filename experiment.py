"""Repository entry point for Experiment Runner."""
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent / "tools" / "exprunner"))
    from exprunner.cli import main
    raise SystemExit(main())
