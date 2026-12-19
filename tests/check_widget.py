"""Simulate the MCP Apps host in Chromium, with synthetic data only."""
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
PANEL = (ROOT / 'ui/codex.html').read_text(encoding='utf-8')
CHATS = [
    dict(chat_id='42', title='Избранное', saved=True, kind='Личный', events=False),
    dict(chat_id='1', title='Учёба', saved=False, kind='Группа', events=True),
    dict(chat_id='2', title='Проектная команда', saved=False, kind='Группа', events=False),
    dict(chat_id='3', title='Мария', saved=False, kind='Личный', events=False),
]
HOST = """
<style>body{margin:0}iframe{width:100%;height:100vh;border:0}</style>
<iframe sandbox="allow-scripts"></iframe>
<script>
const frame=document.querySelector('iframe');
const calls=[];
function post(payload){frame.contentWindow.postMessage({jsonrpc:'2.0',...payload},'*')}
function sendChats(chats){post({method:'ui/notifications/tool-result',params:{structuredContent:{chats}}})}
window.addEventListener('message',event=>{
  if(event.source!==frame.contentWindow)return;
  const {id,method,params}=event.data;
  if(method==='ui/initialize')post({id,result:{protocolVersion:'2026-01-26'}});
  if(method==='ui/notifications/initialized')sendChats([]);
  if(method==='tools/call'){
    calls.push(params);
    if(params.name==='open_telegram_settings')post({id,result:{content:[{type:'text',text:'Открыто локально'}]}});
    if(params.name==='read_messages')post({id,result:{structuredContent:{result:[
      {text:'<img src=x onerror=alert(1)>',date:'2026-10-12T10:11:12Z',outgoing:false}
    ]}}});
  }
});
</script>
"""
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={'width':480, 'height':520})
    page.set_default_timeout(4000)
    page.set_content(HOST)
    page.evaluate('html=>frame.srcdoc=html', PANEL)
    widget = page.frame_locator('iframe')
    widget.locator('#connect').click()
    widget.get_by_text('Открыто локально').wait_for()
    page.evaluate('sendChats', CHATS)
    widget.get_by_text('Учёба', exact=False).wait_for()
    assert page.evaluate('calls') == [dict(name='open_telegram_settings', arguments={})]
    (ROOT / 'work').mkdir(exist_ok=True)
    page.mouse.move(0,0)
    widget.locator('main').screenshot(path=ROOT / 'work/widget.png')
    widget.locator('#search').fill('учё')
    assert widget.locator('.row').count() == 1
    widget.locator('.row').click()
    widget.get_by_text('<img src=x', exact=False).wait_for()
    assert not widget.locator('img').count()
    assert page.evaluate('calls.at(-1)') == dict(name='read_messages', arguments=dict(chat_id='1', limit=20))
    widget.locator('#back').click()
    widget.locator('#search').fill('')
    page.set_viewport_size(dict(width=300, height=540))
    page.emulate_media(color_scheme='dark')
    assert widget.locator('main').evaluate('el=>el.scrollWidth <= el.clientWidth')
    widget.locator('main').screenshot(path=ROOT / 'work/widget-dark.png')
    widget.locator('.row').first.click()
    widget.locator('#messages article').wait_for()
    page.evaluate('sendChats', [])
    widget.locator('#connect').wait_for()
    assert not widget.locator('article').count()
    browser.close()
    print('MCP Apps UI passed: handshake, empty state, private settings, search, read, escaping, reset.')

# Exercise the exact fallback transport used by Codex builds without MCP Apps.
import sys
import tempfile
import threading
from unittest.mock import patch
import httpx
sys.path.insert(0, str(ROOT / 'src'))
import access
import codex_panel

with tempfile.TemporaryDirectory() as tmp, patch.object(access, 'HOME', Path(tmp)), \
        patch.object(codex_panel, 'launch_settings', return_value='Открыто локально') as launch:
    access.save('access.json', dict(account=42, chats={'1':dict(title='Учёба',kind='Группа')}))
    http, url = codex_panel.local_panel()
    origin, token = url.split('/#')
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        headers = {'Origin':origin, 'Authorization':'Bearer '+token}
        with httpx.Client(trust_env=False) as client:
            for override in ({'Origin':'https://example.org'}, {'Host':'example.org'}, {'Authorization':'Bearer bad'}):
                assert client.post(origin+'/tool', headers={**headers, **override},
                                   json={'name':'open_telegram_settings'}).status_code == 403
            launch.assert_not_called()
            assert client.post(origin+'/tool', headers=headers, json={'name':'save'}).status_code == 404
            assert client.post(origin+'/tool', headers=headers,
                               json={'name':'read_messages','arguments':{'chat_id':'2'}}).status_code == 400
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={'width':680,'height':520})
            page.set_default_timeout(4000)
            page.goto(url)
            page.locator('.row').wait_for()
            assert token not in page.url
            with patch.object(access, 'read', return_value=[dict(text='Зачёт', date='2026-01-01T10:00:00Z')]) as read:
                page.locator('.row').click()
                page.get_by_text('Зачёт', exact=False).wait_for()
                read.assert_awaited_once_with('1',20,0)
            page.locator('#back').click()
            page.locator('#settings').click()
            page.get_by_text('Открыто локально').wait_for()
            launch.assert_called_once()
            access.save('access.json', {})
            page.evaluate("window.dispatchEvent(new Event('focus'))")
            page.locator('#connect').wait_for()
            browser.close()
        print('Local dashboard passed: CSP, origin, bearer, read, owner settings, revocation.')
    finally:
        http.shutdown()
        thread.join()
        http.server_close()
