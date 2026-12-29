import os, contextlib, json, msvcrt
from pathlib import Path

OUT = Path(__file__).resolve().parent / "outputs"
LOCK = OUT / "series.lock"
STOP = OUT / "series.stop"


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


@contextlib.contextmanager
def own_lock():
    # Windows releases this region even if the interpreter exits unexpectedly.
    OUT.mkdir(parents=True, exist_ok=True)
    with LOCK.open("a+b") as f:
        if not f.tell():
            f.write(b"0")
            f.flush()
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as err:
            if err.errno not in (11, 13, 36):
                raise
            yield False
            return
        try:
            yield True
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
