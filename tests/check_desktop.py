"""Opt-in native smoke test for disposable or developer Windows/Linux accounts."""
import argparse
from pathlib import Path
import secrets
import sys
import tempfile
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import desktop
import vault


def child(folder):
    # Runs in the scheduler's environment, with no Telegram session or network.
    if sys.platform == 'win32':
        import worker
        job = worker.windows_job()
    path = Path(folder)
    vault.SERVICE = (path / 'service').read_text()
    try:
        vault.credential()
    except Exception as exc:
        (path / 'error').write_text(type(exc).__name__)
        raise
    for _ in range(240):
        (path / 'tick').touch()
        time.sleep(.25)


def check():
    if sys.platform not in ('linux', 'win32'):
        sys.exit('Requires a Windows or systemd Linux user session.')
    tag = 'telegram-mcp-test-' + secrets.token_hex(8)
    with tempfile.TemporaryDirectory(prefix='Telegram MCP ') as folder:
        root = Path(folder)
        (root / 'service').write_text(tag)
        tick = root / 'tick'
        error = root / 'error'
        args = desktop.command(False)[:-1] + [str(Path(__file__).resolve()), '--child', folder]
        with patch.object(desktop, 'UNIT', tag + '.service'), patch.object(desktop, 'TASK_PREFIX', tag + '-'), \
                patch.object(desktop, 'command', return_value=args), patch.object(vault, 'SERVICE', tag):
            backend = desktop.windows if sys.platform == 'win32' else desktop.linux
            try:
                vault.store('sk-' + secrets.token_hex(20))
                try:
                    backend(True, False)
                    for _ in range(120):
                        if error.exists():
                            raise RuntimeError('Scheduled vault lookup: ' + error.read_text())
                        if tick.exists():
                            break
                        time.sleep(.25)
                    else:
                        raise TimeoutError('No user task heartbeat')
                finally:
                    backend(False, False)
                stamp = tick.stat().st_mtime_ns
                time.sleep(1)
                if stamp != tick.stat().st_mtime_ns:
                    raise RuntimeError('Test worker is still running')
            finally:
                if sys.exc_info()[0] is None:
                    vault.delete()
                else:
                    try:
                        vault.delete()
                    except Exception:
                        print('Check test credential cleanup:', tag, file=sys.stderr)
    print('Native vault readback, task startup, background lookup and stop passed.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--native', action='store_true', help='Create and remove a test secret and user task')
    mode.add_argument('--child', help=argparse.SUPPRESS)
    options = parser.parse_args()
    if options.native:
        check()
    else:
        child(options.child)
