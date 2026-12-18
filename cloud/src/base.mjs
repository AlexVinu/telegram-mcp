export const now = () => Math.floor(Date.now()/1000);
export const iso = t => new Date(t*1000).toISOString();
export const sql = (env,q,...args) => env.DB.prepare(q).bind(...args);
export const rows = async (...args) => (await sql(...args).all()).results;
export const one = (...args) => sql(...args).first();
export const bytes = s => new TextEncoder().encode(s);
export const b64 = a => btoa(String.fromCharCode(...new Uint8Array(a)));
export const hash = async s => b64(await crypto.subtle.digest('SHA-256',bytes(s)))
  .replaceAll('+','-').replaceAll('/','_').replaceAll('=','');
export const random = () => crypto.randomUUID().replaceAll('-','')+crypto.randomUUID().replaceAll('-','');
export function equal(a,b) {
  if(typeof a!=='string'||typeof b!=='string'||a.length!==b.length||!b.length) return false;
  let diff=0;
  for(let i=0;i<a.length;i++) diff |= a.charCodeAt(i)^b.charCodeAt(i);
  return diff===0;
}
export function check(ok,code=-32602) {
  if(!ok) throw Object.assign(new Error('Invalid request'),{code});
}
export function json(data,status=200,headers={}) {
  return Response.json(data,{status,headers:{'Cache-Control':'no-store',...headers}});
}
