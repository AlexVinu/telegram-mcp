import {sql,one,now,hash,iso} from './base.mjs';
import {name,drain} from './events.mjs';

export async function receive(env,u,ctx){
  const owner=env.OWNER_ID;
  const link=u.business_connection;
  if(link){
    if(String(link.user.id)!==owner) return;
    const current=await one(env,'SELECT * FROM connection');
    if(current && current.seq>=u.update_id) return;
    await env.DB.batch([
      sql(env,"DELETE FROM chats WHERE id LIKE 'biz:%' AND ?<>?",current?.id??'',link.is_enabled?link.id:''),
      sql(env,'DELETE FROM connection'),sql(env,'INSERT INTO connection VALUES(?,?)',link.is_enabled?link.id:'',u.update_id)]);
    return;
  }
  const m=u.business_message||u.message||u.channel_post;
  if(u.my_chat_member){
    const member=u.my_chat_member;
    if(['left','kicked'].includes(member.new_chat_member.status))
      await sql(env,'DELETE FROM chats WHERE id=?',String(member.chat.id)).run();
    return;
  }
  if(!m || !Number.isSafeInteger(m.chat?.id) || !m.message_id) return;
  const biz=!!u.business_message;
  if(biz && (!m.business_connection_id || !await one(env,'SELECT 1 FROM connection WHERE id=?',m.business_connection_id))) return;
  if(!biz && m.chat.type==='private' && String(m.chat.id)!==owner) return;
  const chat=(biz?'biz:':'')+m.chat.id;
  const title=(m.chat.title||[m.chat.first_name,m.chat.last_name].filter(Boolean).join(' ')||chat).slice(0,160);
  const c=await one(env,`INSERT INTO chats(id,title) VALUES(?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title RETURNING *`,chat,title);
  if((!c.events&&!c.history)||m.from?.is_bot||m.sender_business_bot||
      (String(m.from?.id)===owner && (biz||m.chat.type!=='private'))) return;
  const text=m.text??m.caption??'';
  await storeMessage(env,ctx,chat,m.message_id,m.date,text,u.update_id);
}

export async function storeMessage(env,ctx,chat,mid,date,text,update){
  const eventId='evt_'+await hash(JSON.stringify([chat,mid,update]));
  const body=JSON.stringify({eventId,name,timestamp:iso(date),cursor:null,
    data:{chat_id:chat,message_id:String(mid),text}});
  // Single transaction. Only the first delivery of this Telegram update can enqueue it.
  const writes=await env.DB.batch([
    sql(env,`INSERT OR IGNORE INTO messages SELECT id,?,?,? FROM chats WHERE id=? AND history=1 AND history_since<=?`,
      mid,date,text,chat,date),
    sql(env,`INSERT OR IGNORE INTO queue(sub,eid,body,due) SELECT s.id,?,?,? FROM subs s JOIN chats c ON c.id=s.chat
      WHERE s.chat=? AND c.events=1 AND c.events_since<=? AND s.expires>? AND NOT EXISTS(SELECT 1 FROM seen WHERE id=?)`,
      eventId,body,now(),chat,date,now(),update),
    sql(env,'INSERT OR IGNORE INTO seen VALUES(?,?)',update,now())]);
  if(writes[1].meta.changes) ctx.waitUntil(drain(env));
}

export async function cleanup(env){
  const t=now();
  await env.DB.batch([
    sql(env,'DELETE FROM grants WHERE expires<=?',t),sql(env,'DELETE FROM subs WHERE expires<=?',t),
    sql(env,'UPDATE subs SET old=NULL WHERE old IS NOT NULL AND rotation<=?',t),
    sql(env,'DELETE FROM messages WHERE stamp<?',t-7*86400),
    sql(env,'DELETE FROM seen WHERE stamp<?',t-2*86400)]);
}
