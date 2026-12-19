"""OS-specific paths and exclusive file locks shared by all entry points."""
import errno
import os
from pathlib import Path
import sys
import time


def data_dir():
    if sys.platform == 'darwin':
        return Path.home() / 'Library/Application Support/TelegramMCP'
    if sys.platform == 'win32':
        base = Path(os.environ['LOCALAPPDATA'])
        if not base.is_absolute():
            raise ValueError('LOCALAPPDATA')
        return base / 'TelegramMCP'
    return Path.home() / '.local/share/TelegramMCP'


def exclusive(file, *, wait=False):
    """Lock until close. On Windows lock byte zero, including in an empty file."""
    if sys.platform != 'win32':
        import fcntl
        fcntl.flock(file, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        return
    import msvcrt
    file.seek(0)
    while True:
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            return
        except OSError as exc:
            if exc.errno != errno.EACCES:
                raise
            if not wait:
                raise BlockingIOError from exc
            time.sleep(.05)


def replace(source, target):
    # Windows readers can briefly prevent atomic replacement.
    for attempt in range(21):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if sys.platform != 'win32' or attempt == 20:
                raise
            time.sleep(.025)
