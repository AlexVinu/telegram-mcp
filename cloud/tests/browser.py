"""Smoke test for wrangler dev on port 8894 with the documented dummy keys."""
import hashlib
from pathlib import Path
from base64 import urlsafe_b64encode
from urllib.parse import urlencode, urlsplit, parse_qs
from playwright.sync_api import sync_playwright, expect

origin = 'http://127.0.0.1:8894'
admin = 'local-test-key-' + '0'*20
secret = 'local-test-key-' + '1'*20
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={'width': 830, 'height': 710})
    page.set_default_timeout(5000)
    api = page.request
    for i, title in enumerate(['Новости факультета','Проектная группа','Учебный чат'],1):
        response = api.post(origin+'/telegram', headers={'X-Telegram-Bot-Api-Secret-Token':secret},
            data={'update_id':i,'message':{'message_id':i,'date':1,'chat':{'id':-i,'title':title,'type':'group'}}})
        assert response.ok, (response.status,response.text())
    api.post(origin+'/admin',headers={'Origin':origin,'Authorization':'Bearer '+admin},data={'action':'save','id':'-1','history':False,'events':False})
    page.goto(origin)
    page.locator('#key').fill(admin)
    page.locator('button').first.click()
    page.get_by_text('Новости факультета').wait_for()
    page.locator('article').first.get_by_role('checkbox').last.check()
    page.get_by_text('Сохранено').wait_for()
    page.locator('#reload').click()
    expect(page.locator('[role=status]')).to_have_text('')
    assert page.locator('article').first.get_by_role('checkbox').last.is_checked()
    page.screenshot(path='work/cloud.png')
    page.set_viewport_size({'width':365,'height':750})
    assert page.evaluate('document.body.scrollWidth <= innerWidth')
    verifier='a'*64
    client={'client_id':'https://chatgpt.com/oauth/client.json','redirect_uri':'https://chatgpt.com/connector_platform_oauth_redirect'}
    query=urlencode(dict(client, state='ok',response_type='code',code_challenge_method='S256',
        code_challenge=urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')))
    page.route('https://chatgpt.com/**',lambda route:route.fulfill(body='test'))
    page.goto(origin+'/authorize?'+query)
    page.locator('input').fill(admin)
    page.locator('button').click()
    page.wait_for_url('https://chatgpt.com/**')
    code=parse_qs(urlsplit(page.url).query)['code'][0]
    resp=api.post(origin+'/token',form=dict(client,code=code,code_verifier=verifier,grant_type='authorization_code'))
    assert resp.ok,resp.text()
    headers={'Authorization':'Bearer '+resp.json()['access_token']}
    resp=api.post(origin+'/mcp',headers=headers,data={'jsonrpc':'2.0','id':1,'method':'events/list'})
    assert resp.json()['result']['events'][0]['name']=='message.created'
    browser.close()
    print('Browser, D1, OAuth and MCP discovery passed')
