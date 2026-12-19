"""Private tunnel runtime key. Never fall back to a file or command-line argument."""
import os
import re
import subprocess
import sys

SERVICE = 'local.telegram-mcp.dot'


def validate(key):
    if not re.fullmatch(r'sk-[a-zA-Z0-9_-]{20,512}', key) or key.startswith('sk-admin-'):
        raise ValueError('Нужен ограниченный runtime-ключ.')
    return key


def _command(action, key=None):
    data = None
    if sys.platform == 'darwin':
        args = ['/usr/bin/security']
        uid = str(os.getuid())
        if action == 'store':
            args.append('-i')
            data = f'add-generic-password -U -a {uid} -s {SERVICE} -w {key}\n'.encode()
        else:
            args += ['find-generic-password' if action == 'read' else 'delete-generic-password',
                     '-a', uid, '-s', SERVICE]
            if action == 'read':
                args.append('-w')
    elif sys.platform == 'linux':
        args = ['secret-tool', {'store':'store', 'read':'lookup', 'delete':'clear'}[action]]
        if action == 'store':
            args.append('--label=Telegram MCP Dot')
            data = key.encode()
        args += ['service', SERVICE]
    else:
        raise RuntimeError('Нет системного хранилища ключей')
    result = subprocess.run(args, input=data, capture_output=True, timeout=60, check=True)
    if action == 'read':
        return result.stdout.decode().strip()


def _access(action, key=None):
    if sys.platform != 'win32':
        return _command(action, key)
    import win32cred
    kind = win32cred.CRED_TYPE_GENERIC
    if action == 'store':
        win32cred.CredWrite(dict(Type=kind, TargetName=SERVICE, UserName='Telegram MCP',
                                 CredentialBlob=key,  # CredWrite converts str to WCHAR, CredRead returns bytes.
                                 Persist=win32cred.CRED_PERSIST_LOCAL_MACHINE), 0)
    elif action == 'read':
        return win32cred.CredRead(SERVICE, kind, 0)['CredentialBlob'].decode('utf-16-le')
    else:
        win32cred.CredDelete(SERVICE, kind, 0)


def credential():
    return validate(_access('read'))


def store(key):
    _access('store', validate(key))
    if credential() != key:
        raise ValueError('Не удалось сохранить ключ')


def delete():
    _access('delete')
