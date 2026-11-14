"""A tiny "run" for test_ledger.py: writes four files through the ledger.

Usage: ledger_worker.py <folder> [<point>:<n>]
With a kill point it dies on the spot (os._exit, no cleanup) at action n:
  before-effect  after the ledger's "intent", before the file is written
  after-effect   after the file is written, before the ledger's "done"
  after-done     after the ledger's "done"
"""

import os
import sys
from pathlib import Path

from apagent.io.files import LocalFileStore
from apagent.ledger import ABSENT, PRESENT, UNCLEAR, Ledger


def main() -> int:
    folder = Path(sys.argv[1])
    point, _, at = (sys.argv[2] if len(sys.argv) > 2 else "").partition(":")
    store = LocalFileStore(folder)
    ledger = Ledger(store, "ledger.jsonl")
    report = []
    for n in (1, 2, 3, 4):
        path, data = f"out/{n}.txt", f"file {n}".encode()

        def do(n=n, path=path, data=data):
            if point == "before-effect" and at == str(n):
                os._exit(9)
            store.write_new(path, data)
            store.append_text("writes.log", f"{n}\n")
            if point == "after-effect" and at == str(n):
                os._exit(9)
            return {"bytes": len(data)}

        def check(path=path, data=data):
            if not store.exists(path):
                return ABSENT
            return PRESENT if store.read_bytes(path) == data else UNCLEAR

        outcome = ledger.run(f"write:{n}", "write", {"path": path}, do, check)
        report.append(f"{n}={outcome.status}")
        if point == "after-done" and at == str(n):
            os._exit(9)
    print(" ".join(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
