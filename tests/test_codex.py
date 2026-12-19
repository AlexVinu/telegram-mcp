import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'scripts'))
import access
import codex_panel
import install_codex
import server


class CodexTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(access, 'HOME', self.home))

    def test_dashboard_only_discloses_permitted_metadata(self):
        access.save('api.json', {'api_hash':'secret'})
        access.save('inbox.json', {'chats':{'2':{'title':'private'}}})
        access.save('access.json', {'account':42,'chats':{'1':{'title':'Study'},'42':{'title':'Saved'}},
                                   'events':['1','2'],'auto':True})
        ctx = Mock()
        ctx.session.client_params.capabilities.extensions = {'io.modelcontextprotocol/ui':{}}
        data = server.show_telegram(ctx)
        self.assertNotIn('secret', str(data))
        self.assertNotIn('private', str(data))
        self.assertEqual([x['chat_id'] for x in data.structuredContent['chats']], ['42','1'])
        self.assertTrue(data.structuredContent['chats'][1]['events'])
        access.save('access.json', {})
        self.assertFalse(server.show_telegram(ctx).structuredContent['chats'])

    def test_browser_mode_does_not_send_titles_to_model(self):
        ctx = Mock()
        ctx.session.client_params.capabilities.extensions = {}
        with patch.object(codex_panel, 'open_window', return_value='Открыто'), \
                patch.object(codex_panel, 'snapshot') as snapshot:
            self.assertEqual(server.show_telegram(ctx).content[0].text, 'Открыто')
            snapshot.assert_not_called()

    def test_settings_is_owner_controlled(self):
        with patch.object(sys, 'platform', 'darwin'), patch.object(codex_panel.subprocess, 'run') as run:
            run.return_value.stdout = 'secret-token'
            message = server.open_telegram_settings()
            self.assertEqual(run.call_args.args[0][:3], ['/usr/bin/open','-a','Terminal'])
            self.assertNotIn('secret-token', message)
            self.assertNotIn('http', message)
            run.side_effect = OSError
            self.assertIn('Не удалось', server.open_telegram_settings())

    def test_marketplace_is_portable_and_separate(self):
        path = self.home / 'Локальная папка'
        market = install_codex.marketplace(path, Path(sys.executable))
        catalog = json.loads((market / '.agents/plugins/marketplace.json').read_text())
        plugin = market / catalog['plugins'][0]['source']['path']
        info = json.loads((plugin / '.codex-plugin/plugin.json').read_text())
        self.assertEqual(info['version'], json.loads((ROOT / 'plugin.json').read_text())['version'])
        self.assertEqual(info['name']+'@'+catalog['name'], install_codex.SELECTOR)
        self.assertTrue((plugin / info['interface']['logo']).is_file())
        self.assertTrue((plugin / info['skills'] / 'telegram/SKILL.md').is_file())
        config = json.loads((plugin / info['mcpServers']).read_text())['mcpServers']['telegram']
        self.assertEqual(config['args'][-1], str(path / 'src/server.py'))
        self.assertFalse(list(market.rglob('*.session')))

    def test_combined_catalog_and_upgrade(self):
        uid = 'asdk_app_' + '1' * 32
        market = install_codex.marketplace(self.home, Path(sys.executable), uid)
        plugin = market / 'plugins' / install_codex.PLUGIN
        install_codex.marketplace(self.home, Path(sys.executable))
        manifest = json.loads((plugin / '.codex-plugin/plugin.json').read_text())
        self.assertTrue((plugin / manifest['mcpServers']).exists())
        link = json.loads((plugin / manifest['apps']).read_text())['apps']['telegram_mac']
        self.assertEqual(link, dict(id=uid, required=False))
        with self.assertRaises(SystemExit):
            install_codex.marketplace(self.home, Path(sys.executable), 'invalid')

    def test_status_excludes_private_data(self):
        access.save('delivery.json', dict(status=200, stamp=123, secret='hidden'))
        result = server.telegram_dot_status()
        self.assertEqual(result['last_http_status'], 200)
        self.assertNotIn('hidden', str(result))
        self.assertEqual(result['subscriptions'], 0)

    def test_do_not_replace_unrelated_folder(self):
        with self.assertRaises(SystemExit):
            install_codex.runtime(self.home)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_personal_bundle_preserves_connector_only(self):
        import zipfile
        import build_personal
        source = self.home / 'export.zip'
        output = self.home / 'bundle.zip'
        connector = 'asdk_app_' + '2' * 32
        with zipfile.ZipFile(source, 'w') as archive:
            archive.writestr(build_personal.MANIFEST, json.dumps(dict(
                name='demo', author={'name':'test'}, interface={'developerName':'test'})))
            archive.writestr('.app.json', json.dumps({'apps':{'demo':{'id':connector}}}))
            archive.writestr('private.txt', 'private')
        build_personal.build(source, output)
        with zipfile.ZipFile(output) as archive:
            self.assertNotIn('private.txt', archive.namelist())
            self.assertEqual(json.loads(archive.read('.app.json'))['apps']['demo']['id'], connector)
            self.assertIn('telegram', json.loads(archive.read('.mcp.json'))['mcpServers'])
        with self.assertRaises(FileExistsError):
            build_personal.build(source, output)
