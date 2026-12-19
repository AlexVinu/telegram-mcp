"""Check the files Git would publish. Never print a matched secret."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
# Include paths already tracked by Git even if a later .gitignore would hide them.
PRIVATE = (
    ".app.json", ".mcp.json", "mcp.json", "api.json", "access.json", "telegram.session", "telegram.session-journal",
    "events.sqlite", "events.sqlite-wal", "inbox.json", "tunnel.json", "pending-tunnel.json",
    "dot.yaml", "health.url", ".env", ".env.local", "cloud/.secrets.json",
    "cloud/.dev.vars", "cloud/personal.json", "cloud/wrangler.json", "northflank.json",
    "worker.json", "runtime.tmp", "private.key", "credentials.json", "work/report.txt",
    ".venv/bin/python", "cloud/node_modules/lib/index.js", "dist/telegram-mcp.zip",
)
PATTERNS = {
    'home path': r'/(?:Users|home)/[^/\s]+/|[A-Za-z]:\\Users\\[^\\]+\\',
    'Telegram bot token': r'\b\d{6,}:[\w-]{25,}',
    'credentials': r'\b(?:sk-|gh[pousr]_|github_pat_|whsec_)[a-zA-Z0-9_+/=-]{20,}',
    'Telegram session': r'(?<![\w-])1[A-Za-z0-9_-]{350,}={0,2}',
    'API hash': r'(?i)\bapi_hash\b[\x22\x27\s:=]+[a-f0-9]{32}\b',
    'private key': r'-----BEGIN [A-Z ]*PRIVATE KEY-----',
    'account ID': r'\b(?:org-|proj_|tunnel_|plugin_asdk_app_)[A-Za-z0-9_-]{16,}',
    'email': r'[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}',
    'phone': r'(?<!\w)\+[1-9][0-9]{9,14}\b',
}


def git(*args):
    return subprocess.check_output(['git', *args], cwd=ROOT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--gitleaks', metavar='PATH', help='Run Gitleaks on a clean copy')
    parser.add_argument('--zip', action='store_true', help='Write a source archive to dist/')
    parser.add_argument('--codex-zip', action='store_true', help='Build the Codex installer bundle')
    args = parser.parse_args()
    errors = []
    for path in PRIVATE:
        if subprocess.run(['git','check-ignore','--no-index','-q','--',path],cwd=ROOT).returncode:
            errors.append(f'Missing ignore rule: {path}')
    names = sorted(set(git('ls-files','--cached','--others','--exclude-standard','-z').decode().split('\0'))-{''})
    ignored = git('ls-files','--cached','--ignored','--exclude-standard','-z').decode().split('\0')
    errors.extend(f'Tracked ignored file: {name}' for name in ignored if name)
    for name in names:
        src=ROOT/name
        if not src.is_file() or src.is_symlink() or not src.resolve().is_relative_to(ROOT):
            errors.append(f'Not a regular file: {name}')
            continue
        if src.suffix=='.command' and not os.access(src,os.X_OK):
            errors.append(f'Not executable: {name}')
        if src.suffix=='.png' and name.startswith('docs/assets/'):
            continue  # Review screenshots separately before release.
        try:
            lines=src.read_text(encoding='utf-8').splitlines()
        except UnicodeDecodeError:
            errors.append(f'Unexpected binary: {name}')
            continue
        for line_num,line in enumerate(lines,1):
            for label,pattern in PATTERNS.items():
                if re.search(pattern,line):
                    errors.append(f'{name}:{line_num}: {label}')
    if errors:
        sys.exit('\n'.join(errors))
    print(f'Checked {len(names)} files and {len(PRIVATE)} ignore rules.')
    if args.codex_zip:
        selected = {'LICENSE', 'SECURITY.md', 'requirements.txt', 'Настройки.command',
                    'Установить в Codex.command', 'Install-Codex.cmd', 'scripts/install_codex.py',
                    'scripts/telegram.py', 'tests/check_tunnel.py', 'docs/codex.md', 'docs/assets/codex.png'}
        selected.update(n for n in names if n.startswith(('src/', 'ui/', 'plugins/telegram-mcp/')))
        missing = selected - set(names)
        if missing:
            sys.exit(f'Missing installer files: {sorted(missing)}')
        out = ROOT / 'dist/Telegram-MCP-Codex.zip'
        out.parent.mkdir(exist_ok=True)
        with zipfile.ZipFile(out, 'w') as archive:
            for name in sorted(selected):
                rel = 'README.md' if name == 'docs/codex.md' else name
                entry = zipfile.ZipInfo('Telegram MCP/' + rel)
                entry.create_system = 3
                entry.external_attr = (0o100755 if name.endswith('.command') else 0o100644) << 16
                data = (ROOT / name).read_bytes()
                if name.endswith('.cmd'):
                    data = data.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')
                archive.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)
        print(out.relative_to(ROOT))
    if args.gitleaks or args.zip:
        with tempfile.TemporaryDirectory() as td:
            copy=Path(td)/'source'
            for name in names:
                dest=copy/name
                dest.parent.mkdir(parents=True,exist_ok=True)
                dest.write_bytes((ROOT/name).read_bytes())
            if args.gitleaks:
                subprocess.run([args.gitleaks,'dir','--no-banner','--redact=100',str(copy)],check=True)
            if args.zip:
                out=ROOT/'dist/telegram-mcp.zip'
                out.parent.mkdir(exist_ok=True)
                with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_DEFLATED) as archive:
                    for name in names:
                        entry=zipfile.ZipInfo('telegram-mcp/'+name)
                        entry.external_attr=(0o100755 if name.endswith('.command') else 0o100644)<<16
                        archive.writestr(entry,(copy/name).read_bytes(),compress_type=zipfile.ZIP_DEFLATED)
                print(out.relative_to(ROOT))


if __name__=='__main__':
    main()
