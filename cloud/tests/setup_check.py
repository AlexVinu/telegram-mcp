"""Simulate installation without connecting to Telegram or Cloudflare."""
import importlib.util
import tempfile
import json
from pathlib import Path
from unittest.mock import patch
from contextlib import redirect_stdout
import io

spec = importlib.util.spec_from_file_location('setup_cloud',Path(__file__).resolve().parents[1]/'scripts/setup.py')
setup=importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)
addresses=[]
def telegram(token,method,**kwargs):
    if method=='getMe':
        return dict(username='test_bot',id=4567)
    if method=='getWebhookInfo':
        return dict(url=addresses[-1] if addresses else '')
    if method=='getUpdates':
        return [dict(message=dict(chat=dict(id=9,type='private'),text='a'*20))]
    assert method=='setWebhook' and len(kwargs['secret_token'])>=32
    addresses.append(kwargs['url'])

def cli(*args,**kwargs):
    if args[:2]==('d1','list'):
        return json.dumps([dict(name='telegram-dot-aaaaaaaa',uuid='fake-test')])
    if args[0]=='deploy':
        assert '4567:secret' not in setup.KEYS.read_text()
        return 'https://telegram-dot-aaaaaaaa.test.workers.dev'

with tempfile.TemporaryDirectory() as tmp:
    setup.CLI=Path(__file__).resolve()  # No actual Wrangler process in this simulation.
    setup.KEYS=Path(tmp)/'keys'
    setup.CONFIG=Path(tmp)/'config'
    setup.wrangler=cli
    setup.telegram=telegram
    out=io.StringIO()
    with patch('shutil.which',return_value='node'),patch('builtins.input',side_effect=['ДА','','ДА']),patch('getpass.getpass',return_value='4567:secret'),patch('secrets.token_hex',side_effect=lambda n:'a'*(n*2)),redirect_stdout(out):
        setup.main()
        setup.main()
    assert addresses==['https://telegram-dot-aaaaaaaa.test.workers.dev/telegram']*2
    assert '4567:secret' not in out.getvalue()
    assert json.loads(setup.KEYS.read_text())['ADMIN_KEY'] not in out.getvalue()
    assert json.loads(setup.KEYS.read_text())['OWNER_ID']=='9'
    assert setup.KEYS.stat().st_mode & 0o077==0
print('Mocked first setup and redeployment passed')
