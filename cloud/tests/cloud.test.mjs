import {test} from 'node:test';
import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {readFileSync} from 'node:fs';
import {createHmac} from 'node:crypto';
import worker from '../src/worker.mjs';
import {now,hash,random} from '../src/base.mjs';
import {drain} from '../src/events.mjs';

const origin='https://test.workers.dev',admin=random(),tg=random(),owner='51';
const client_id='https://chatgpt.com/oauth/client.json',redirect_uri='https://chatgpt.com/connector_platform_oauth_redirect';
function fixture(){
  const db=new DatabaseSync(':memory:');
  db.exec(readFileSync(new URL('../migrations/0001_init.sql',import.meta.url),'utf8'));
  const env={OWNER_ID:owner,ADMIN_KEY:admin,WEBHOOK_KEY:tg,DB:{
    prepare:q=>({bind:(...args)=>({
      first:()=>db.prepare(q).get(...args),all:()=>({results:db.prepare(q).all(...args)}),
      run:()=>({meta:db.prepare(q).run(...args)})})}),
    batch:stmts=>stmts.map(stmt=>stmt.run())}};
  const post=async(path,data,headers={})=>{
    const jobs=[];
    const r=await worker.fetch(new Request(origin+path,{method:'POST',headers:{origin,...headers},
      body:data instanceof URLSearchParams?data:JSON.stringify(data)}),env,{waitUntil:p=>jobs.push(p)});
    await Promise.all(jobs);
    return r;
  };
  const settings=async data=>(await post('/admin',data,{authorization:'Bearer '+admin})).json();
  const telegram=async data=>assert.equal((await post('/telegram',data,{'X-Telegram-Bot-Api-Secret-Token':tg})).status,200);
  async function login(){
    const verifier=random();
    const params=new URLSearchParams({client_id,redirect_uri,code_challenge:await hash(verifier),
      code_challenge_method:'S256',response_type:'code',state:'test'});
    const r=await post('/authorize?'+params,new URLSearchParams({key:admin}));
    assert.equal(r.status,303);
    const u=new URL(r.headers.get('Location'));
    assert.equal(u.searchParams.get('iss'),origin);
    const grant=new URLSearchParams({client_id,redirect_uri,code:u.searchParams.get('code'),code_verifier:verifier,grant_type:'authorization_code'});
    const tokens=await (await post('/token',grant)).json();
    assert.equal((await post('/token',grant)).status,400);
    const rotate=new URLSearchParams({client_id,grant_type:'refresh_token',refresh_token:tokens.refresh_token});
    const result=await (await post('/token',rotate)).json();
    assert.equal((await post('/token',rotate)).status,400);
    assert.ok(result.access_token);
    return async(method,params={})=>(await post('/mcp',{jsonrpc:'2.0',id:1,method,params},{authorization:'Bearer '+result.access_token})).json();
  }
  return {env,post,settings,telegram,login,db};
}
const incoming=id=>({update_id:id,message:{date:now(),message_id:id,chat:{id:-45,title:'Тест',type:'group'},text:'Сообщение '+id}});
const allow=(history,events)=>({action:'save',id:'-45',history,events});
const key='whsec_'+btoa(random().slice(0,32));
const subscription={name:'message.created',arguments:{chat_id:'-45'},delivery:{mode:'webhook',url:'https://chatgpt.com/test',secret:key}};

test('Authorization and business chat isolation',async()=>{
  const {post,telegram,settings,login}=fixture();
  for(const [path,status] of [['/admin',403],['/mcp',401],['/telegram',403]])assert.equal((await post(path,{})).status,status);
  const rpc=await login();
  assert.ok((await rpc('initialize')).result.capabilities.events);
  const biz={...incoming(1).message,business_connection_id:'link'};
  await telegram({business_message:biz,update_id:1});
  assert.deepEqual(await settings({action:'list'}),[]);
  await telegram({business_connection:{id:'link',user:{id:51},is_enabled:true},update_id:2});
  await telegram({business_message:biz,update_id:3});
  assert.equal((await settings({action:'list'}))[0].id,'biz:-45');
  await telegram({business_connection:{id:'link',user:{id:51},is_enabled:false},update_id:4});
  assert.deepEqual(await settings({action:'list'}),[]);
  await settings({action:'disconnect'});
  assert.equal((await rpc('tools/list')).error,'unauthorized');
});

test('Permissions, challenge, HMAC, retries, deduplication, refresh and revocation',async t=>{
  const {telegram,settings,login,env,db}=fixture();
  const rpc=await login(),sub=p=>rpc('events/subscribe',p);
  const read=()=>rpc('tools/call',{name:'read_messages',arguments:{chat_id:'-45'}});
  const sent=[];
  let fail=true,challenge=false;
  t.mock.method(globalThis,'fetch',async(url,{headers,body,redirect})=>{
    assert.equal(redirect,'manual');
    const data=JSON.parse(body);
    const signature=createHmac('sha256',Buffer.from(key.slice(6),'base64'))
      .update([headers['webhook-id'],headers['webhook-timestamp'],body].join('.')).digest('base64');
    assert.ok(headers['webhook-signature'].includes('v1,'+signature));
    if(data.type)return Response.json({challenge:challenge?data.challenge:'no'});
    sent.push(data);
    return new Response(null,{status:fail?503:204});
  });
  await telegram(incoming(1));
  assert.ok((await sub(subscription)).error);
  assert.ok((await read()).error);
  await settings(allow(false,true));
  assert.ok((await sub({...subscription,delivery:{...subscription.delivery,url:'https://127.0.0.1/'}})).error);
  assert.equal((await sub(subscription)).error.code,-32015);
  challenge=true;
  const id=(await sub(subscription)).result.id;
  assert.equal((await sub(subscription)).result.id,id);
  await telegram(incoming(2));
  assert.equal(sent.length,1);
  assert.ok((await read()).error);
  fail=false;
  db.exec('UPDATE queue SET due=0');
  await drain(env);
  assert.equal(sent[1].eventId,sent[0].eventId);
  await telegram(incoming(2));
  assert.equal(sent.length,2);
  await settings(allow(true,true));
  await telegram(incoming(3));
  assert.equal(JSON.parse((await read()).result.content[0].text).length,1);
  await rpc('events/unsubscribe',subscription);
  await telegram(incoming(4));
  assert.equal(sent.length,3);
  await sub(subscription);
  await settings(allow(false,false));
  assert.equal(db.prepare('SELECT count(*) n FROM messages').get().n,0);
  assert.equal(db.prepare('SELECT count(*) n FROM subs').get().n,0);
  await telegram(incoming(5));
  assert.equal(sent.length,3);
});

test('History starts separately and rejects old updates. Expired subscriptions stop delivery.',async t=>{
  const {telegram,settings,login,db}=fixture();
  const rpc=await login();
  await telegram(incoming(1));
  await settings(allow(false,true));
  db.exec('UPDATE chats SET events_since=0');
  await settings(allow(true,true));
  const delayed=incoming(2);
  delayed.message.date-=600;
  await telegram(delayed);
  assert.equal(db.prepare('SELECT count(*) n FROM messages').get().n,0);
  let attempts=0;
  t.mock.method(globalThis,'fetch',async(url,{body})=>{
    attempts++;
    return Response.json({challenge:JSON.parse(body).challenge});
  });
  assert.ok((await rpc('events/subscribe',subscription)).result.id);
  db.exec('UPDATE subs SET expires=0');
  await telegram(incoming(3));
  assert.equal(attempts,1);
  assert.equal(db.prepare('SELECT count(*) n FROM messages').get().n,1);
});
