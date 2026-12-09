"""Run the orchestration UI: python3 -m patchwright.ui [--port 8765] [--runs-dir DIR]."""
import argparse
import os

from .runs import RunManager
from .server import make_server


def main() -> int:
    parser = argparse.ArgumentParser(prog="patchwright-ui")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--runs-dir", default=os.path.join(os.path.expanduser("~"), ".patchwright", "runs"))
    args = parser.parse_args()
    server = make_server(RunManager(args.runs_dir), port=args.port)
    print(f"Patchwright UI on http://127.0.0.1:{args.port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
