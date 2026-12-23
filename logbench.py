"""Start LogBench on the repository's logs directory."""
from pathlib import Path
import sys

if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    sys.path.insert(0, str(root / "tools" / "logbench" / "server"))
    from main import main
    if not any(arg == "--logs" or arg.startswith("--logs=") for arg in sys.argv):
        (root / "logs").mkdir(exist_ok=True)
        sys.argv.extend(["--logs", str(root / "logs")])
    raise SystemExit(main())
