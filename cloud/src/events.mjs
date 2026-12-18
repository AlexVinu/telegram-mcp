import {now,iso,sql,one,rows,b64,hash,bytes,random,check,equal} from './base.mjs';
export const name='message.created';
export const schema=fields=>({type:'object',properties:Object.fromEntries(fields.map(k=>[k,{type:'string'}])),required:fields,additionalProperties:false});
export const definition={name,description:'Incoming Telegram message. Use chat_id from list_chats with events enabled.',
  delivery:['webhook'],inputSchema:schema(['chat_id']),payloadSchema:schema(['chat_id','message_id','text'])};

function callback(url){
  const u=new URL(url);
  check(u.protocol==='https:' && !u.username && !u.password && !u.port && !u.hash &&
    /^(?:[a-z0-9-]+\.)*(?:chatgpt\.com|openai\.com)$/.test(u.hostname));
  return u.href;
}
function decode(key){
  check(typeof key==='string' && /^whsec_[A-Za-z0-9+/]{32,86}={0,2}$/.test(key));
  const raw=Uint8Array.from(atob(key.slice(6)),c=>c.charCodeAt(0));
  check(raw.length>=24 && raw.length<=64);
  return raw;
}
async function sign(key,data){
  const k=await crypto.subtle.importKey('raw',decode(key),{name:'HMAC',hash:'SHA-256'},false,['sign']);
  return 'v1,'+b64(await crypto.subtle.sign('HMAC',k,bytes(data)));
}
async function send(s,id,body){
  const stamp=String(now());
  const keys=s.old && s.rotation>now()?[s.key,s.old]:[s.key];
  const signatures=await Promise.all(keys.map(k=>sign(k,[id,stamp,body].join('.'))));
  return fetch(callback(s.url),{method:'POST',redirect:'manual',signal:AbortSignal.timeout(7000),body,
    headers:{'Content-Type':'application/json','webhook-id':id,'webhook-timestamp':stamp,
      'webhook-signature':signatures.join(' '),'X-MCP-Subscription-Id':s.id}});
}

export async function subscribe(env,p,remove){
  const d=p.delivery,chat=p.arguments?.chat_id;
  check(p.name===name && typeof chat==='string' && Object.keys(p.arguments).length===1 && d?.mode==='webhook');
  const url=callback(d.url);
  const id='sub_'+await hash(JSON.stringify([env.OWNER_ID,url,name,chat]));
  if(remove){
    await sql(env,'DELETE FROM subs WHERE id=?',id).run();
    return {};
  }
  check(await one(env,'SELECT 1 FROM chats WHERE id=? AND events=1',chat));
  const ttl=p.ttlMs??86400000;
  check(Number.isSafeInteger(ttl)&&ttl>0);
  decode(d.secret);
  const previous=await one(env,'SELECT * FROM subs WHERE id=?',id);
  let verified=previous?.verified||0;
  if(verified<now()-600 || previous?.key!==d.secret){
    const challenge=random();
    try{
      const response=await send({id,url,key:d.secret},'verify_'+random(),JSON.stringify({type:'verification',challenge}));
      check(response.ok && equal((await response.json()).challenge,challenge));
      verified=now();
    }catch(err){
      throw Object.assign(new Error('CallbackEndpointError'),{code:-32015,reason:err.name==='TimeoutError'?'timeout':'challenge_failed'});
    }
  }
  const expires=now()+Math.max(60,Math.min(86400,Math.floor(ttl/1000)));
  const rotate=previous && previous.key!==d.secret;
  const result=await sql(env,`INSERT INTO subs
    SELECT ?,?,?,?,?,?,?,? WHERE EXISTS(SELECT 1 FROM chats WHERE id=? AND events=1)
    ON CONFLICT(id) DO UPDATE SET key=excluded.key,old=excluded.old,rotation=excluded.rotation,
    expires=excluded.expires,verified=excluded.verified`,
    id,chat,url,d.secret,rotate?previous.key:previous?.old??null,rotate?now()+300:previous?.rotation??0,expires,verified,chat).run();
  check(result.meta.changes>0);
  return {id,refreshBefore:iso(expires),cursor:null,truncated:false};
}

export async function drain(env){
  const due=await rows(env,'SELECT sub,eid FROM queue WHERE due<=? ORDER BY due LIMIT 5',now());
  await Promise.all(due.map(async ({sub,eid})=>{
    const item=await one(env,`UPDATE queue SET due=?,tries=tries+1 WHERE sub=? AND eid=? AND due<=? RETURNING *`,now()+60,sub,eid,now());
    if(!item) return;
    const s=await one(env,'SELECT s.* FROM subs s JOIN chats c ON c.id=s.chat WHERE s.id=? AND c.events=1 AND expires>?',sub,now());
    let status=410;
    if(s){
      try{status=(await send(s,eid,item.body)).status;}catch{status=503;}
    }
    if(status===410) await sql(env,'DELETE FROM subs WHERE id=? AND expires<=?',sub,s?.expires??now()).run();
    if(item.tries<5 && (status===408||status===429||status>=500)){
      await sql(env,'UPDATE queue SET due=? WHERE sub=? AND eid=?',now()+30*2**item.tries,sub,eid).run();
    }else{
      await sql(env,'DELETE FROM queue WHERE sub=? AND eid=?',sub,eid).run();
      if(status>=300) console.warn('Webhook delivery ended',status);
    }
  }));
}
