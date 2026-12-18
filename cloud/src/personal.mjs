import {check,now,json,one,sql} from './base.mjs';
import {storeMessage} from './telegram.mjs';

const valid=id=>typeof id==='string' && /^-?[1-9]\d{0,15}$/.test(id);

// This endpoint is private to the account relay. It has no management or read tools.
export async function personal(env,ctx,p){
  check(p.owner===env.OWNER_ID);
  if(p.action==='catalog'){
    check(Array.isArray(p.chats) && p.chats.length<=30);
    const ids=p.chats.map(c=>c.id);
    check(new Set(ids).size===ids.length);
    const batch=p.chats.map(({id,title})=>{
      check(valid(id) && typeof title==='string' && title.length<=200);
      return sql(env,`INSERT INTO chats(id,title) VALUES(?,?) ON CONFLICT(id)
        DO UPDATE SET title=excluded.title WHERE title<>excluded.title`,id,title);
    });
    batch.push(sql(env,'DELETE FROM chats WHERE id NOT IN (SELECT value FROM json_each(?))',JSON.stringify(ids)));
    await env.DB.batch(batch);
    return json({ok:true});
  }
  if(p.action==='heartbeat'){
    await sql(env,'INSERT OR REPLACE INTO connection(id,seq) VALUES(?,?)',p.owner,now()).run();
    return json({ok:true});
  }
  check(valid(p.chat));
  const allowed=await one(env,`SELECT 1 FROM chats c WHERE id=? AND
    ((history=1 AND history_since<=?) OR (events=1 AND events_since<=? AND
    EXISTS(SELECT 1 FROM subs s WHERE s.chat=c.id AND s.expires>?)))`,p.chat,p.date,p.date,now());
  if(!allowed) return json({allow:false});
  if(p.action==='check') return json({allow:true});
  check(p.action==='message' && Number.isSafeInteger(p.mid) && p.mid>0 &&
    Number.isSafeInteger(p.date) && p.date<=now()+60 && p.date>=now()-86400 &&
    typeof p.text==='string' && p.text.length<=16384);
  // Telegram message IDs are only unique within a peer. Use a negative 48-bit
  // namespace for personal updates in the existing INTEGER deduplication table.
  const key=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(p.chat+':'+p.mid));
  const n=Array.from(new Uint8Array(key,0,6)).reduce((acc,b)=>acc*256+b,0);
  await storeMessage(env,ctx,p.chat,p.mid,p.date,p.text,-1-n);
  return json({ok:true});
}
