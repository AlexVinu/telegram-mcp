const $=q=>document.querySelector(q);
let key='',chats=[];
async function request(action,data={}){
  const status=$('[role=status]');
  status.textContent='Подождите…';
  $('section').inert=true;
  try{
    const r=await fetch('/admin',{method:'POST',headers:{Authorization:'Bearer '+key,'Content-Type':'application/json'},
      body:JSON.stringify({action,...data})});
    if(!r.ok) throw Error();
    chats=await r.json();
    if(action==='list'){
      const info=await fetch('/admin',{method:'POST',headers:{Authorization:'Bearer '+key,'Content-Type':'application/json'},
        body:JSON.stringify({action:'status'})});
      const {personal,last}=await info.json();
      $('#relay').hidden=!personal;
      if(personal) $('#relay').textContent='Личный аккаунт · '+(last?
        (Date.now()/1000-last<150?'На связи':'Нет свежего сигнала')+' · '+new Date(last*1000).toLocaleString('ru-RU'):
        'Ожидаем подключения Telegram');
    }
    $('form').hidden=true;
    $('section').hidden=false;
    status.textContent=action==='save'?'Сохранено':action==='disconnect'?'Токены и подписки отозваны':'';
  }catch{status.textContent='Ошибка. Проверьте ключ и обновите список.'}
  finally{$('section').inert=false;render()}
}
function render(){
  const rows=$('#rows');
  rows.replaceChildren();
  for(const chat of chats){
    if(!(chat.title+' '+chat.id).toLowerCase().includes($('#search').value.toLowerCase())) continue;
    const row=document.createElement('article');
    const title=document.createElement('div'),detail=document.createElement('small');
    title.textContent=chat.title;
    detail.textContent=chat.id+' · Подписок: '+chat.active;
    title.append(detail);
    row.append(title);
    for(const [field,label] of [['history','История'],['events','События']]){
      const box=document.createElement('input'),wrap=document.createElement('label');
      box.type='checkbox';
      box.checked=!!chat[field];
      box.onchange=()=>{
        if(box.checked&&!$('#relay').hidden&&!confirm('Подтвердите, что у вас есть необходимые разрешения участников на обработку этого чата в Dot.')){box.checked=false;return}
        if(!box.checked&&!confirm(field==='history'?'Удалить сохранённую историю чата?':'Отменить подписки чата?')){box.checked=true;return}
        request('save',{id:chat.id,history:!!chat.history,events:!!chat.events,[field]:box.checked});
      };
      wrap.append(box,label);
      row.append(wrap);
    }
    rows.append(row);
  }
  if(!rows.childElementCount) rows.textContent=chats.length?'Нет совпадений':$('#relay').hidden?'Пока пусто. Дождитесь сообщения, доступного боту, и обновите список.':'Пока пусто. Проверьте запуск сервиса и выбранные чаты.';
}
$('form').onsubmit=e=>{e.preventDefault();key=$('#key').value.trim();$('#key').value='';request('list')};
$('#reload').onclick=()=>request('list');
$('#exit').onclick=()=>location.reload();
$('#revoke').onclick=()=>{if(confirm('Отозвать все токены и подписки ChatGPT?')) request('disconnect')};
$('#search').oninput=render;
