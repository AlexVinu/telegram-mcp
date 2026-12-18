import {now,hash,sql,one,equal,random,json} from './base.mjs';
const client='https://chatgpt.com/oauth/client.json';
const redirect='https://chatgpt.com/connector_platform_oauth_redirect';
const scope='telegram:read';
const login=`<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Подключение ChatGPT</title><link rel="stylesheet" href="/style.css"><main>
<h1>Подключить ChatGPT?</h1><p>ChatGPT получит доступ к разрешённым чатам и подпискам. Продолжайте, только если сами начали подключение.</p>
<form method="post"><label>Ключ владельца<input type="password" name="key" autocomplete="off" required></label>
<button>Разрешить доступ</button></form></main></html>`;

export async function oauth(req,env,url){
  const {origin,pathname:path}=url;
  const resource=origin+'/mcp';
  if(['/\.well-known/oauth-protected-resource','/.well-known/oauth-protected-resource/mcp'].includes(path))
    return json({resource,authorization_servers:[origin],scopes_supported:[scope]});
  if(path==='/.well-known/oauth-authorization-server') return json({
    issuer:origin,authorization_endpoint:origin+'/authorize',token_endpoint:origin+'/token',
    authorization_response_iss_parameter_supported:true,client_id_metadata_document_supported:true,
    grant_types_supported:['authorization_code','refresh_token'],response_types_supported:['code'],
    code_challenge_methods_supported:['S256'],token_endpoint_auth_methods_supported:['none'],scopes_supported:[scope]});
  const bad=()=>json({error:'invalid_request'},400);
  const valid=(p,refresh=false)=>p.get('client_id')===client && (refresh||p.get('redirect_uri')===redirect) &&
    (!p.has('resource')||p.get('resource')===resource) && (!p.has('scope')||p.get('scope')===scope);
  if(path==='/authorize'){
    const p=url.searchParams;
    if(!valid(p)||p.get('response_type')!=='code'||!p.get('state')||p.get('code_challenge_method')!=='S256'||
        !/^[\w-]{43}$/.test(p.get('code_challenge')||'')) return bad();
    if(req.method==='GET') return new Response(login,{headers:{'content-type':'text/html;charset=utf-8',
      'content-security-policy':"default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self' https://chatgpt.com",
      'cache-control':'no-store','referrer-policy':'same-origin'}});
    if(req.method!=='POST'||req.headers.get('origin')!==origin||!equal((await req.formData()).get('key'),env.ADMIN_KEY)) return bad();
    const code=random();
    await sql(env,'INSERT INTO grants VALUES(?,?,?,?)',await hash(code),'code',p.get('code_challenge'),now()+90).run();
    const to=new URL(redirect);
    to.search=new URLSearchParams({code,state:p.get('state'),iss:origin});
    return new Response(null,{status:303,headers:{location:to.href,'cache-control':'no-store','referrer-policy':'same-origin'}});
  }
  if(path==='/token' && req.method==='POST'){
    const p=await req.formData();
    const refresh=p.get('grant_type')==='refresh_token';
    if(refresh?!valid(p,true):
        !(valid(p)&&p.get('grant_type')==='authorization_code'&&/^[\w.~_-]{43,128}$/.test(p.get('code_verifier')||''))) return bad();
    const secret=p.get(refresh?'refresh_token':'code');
    if(!secret) return bad();
    const grant=await one(env,'DELETE FROM grants WHERE hash=? AND kind=? AND expires>? AND value=? RETURNING kind',
      await hash(secret),refresh?'refresh':'code',now(),refresh?'':await hash(p.get('code_verifier')));
    if(!grant) return json({error:'invalid_grant'},400);
    const access=random(), renew=random();
    await env.DB.batch([sql(env,'INSERT INTO grants VALUES(?,?,?,?)',await hash(access),'access','',now()+3600),
      sql(env,'INSERT INTO grants VALUES(?,?,?,?)',await hash(renew),'refresh','',now()+2592000)]);
    return json({access_token:access,refresh_token:renew,token_type:'Bearer',scope,expires_in:3600});
  }
  return bad();
}
export async function authorized(req,env){
  const token=req.headers.get('authorization')?.match(/^Bearer ([\da-f]{64})$/i)?.[1];
  return token && await one(env,"SELECT 1 FROM grants WHERE hash=? AND kind='access' AND expires>?",await hash(token),now());
}
