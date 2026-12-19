const el = id => document.getElementById(id);
const token = location.hash.slice(1);
history.replaceState(null, "", "/");
let state, selected, events, shared = false;

async function request(path, payload) {
  const res = await fetch(path, {method: "POST", headers: {Authorization: "Bearer " + token},
    body: JSON.stringify(payload)});
  if (!res.ok) throw Error();
  return res.json();
}

function render(saved = false) {
  const query = el("search").value.trim().toLowerCase();
  const rows = el("rows");
  rows.replaceChildren();
  const entries = Object.entries(state.chats).sort(([a],[b]) => Number(b === state.account) - Number(a === state.account));
  for (const [id, chat] of entries) {
    const savedChat = id === state.account || (state.demo && chat.title === "Избранное");
    const aliases = savedChat ? " избранное saved messages заметки" : "";
    if ((shared && !selected.has(id)) || !(chat.title + " " + id + aliases).toLowerCase().includes(query)) continue;
    const label = document.createElement("article");
    const title = document.createElement("div");
    title.textContent = chat.title;
    title.dir = "auto";
    const meta = document.createElement("small");
    meta.textContent = chat.kind + " · " + id;
    if (savedChat) meta.textContent += " · События включают ваши записи";
    const toggle = document.createElement("input");
    const readLabel = document.createElement("label");
    readLabel.append(toggle,"Чтение");
    toggle.type = "checkbox";
    toggle.checked = selected.has(id);
    toggle.onchange = () => {
      if (toggle.checked) selected.add(id); else {selected.delete(id); events.delete(id)}
      render();
      document.getElementById("chat-" + id)?.focus({preventScroll:true});
    };
    toggle.id = "chat-" + id;
    title.append(meta);
    label.append(title, readLabel);
    if (!state.personal) {
      const notify = document.createElement("input");
      notify.type = "checkbox";
      notify.id = "dot-" + id;
      notify.checked = events.has(id);
      notify.disabled = !selected.has(id) || !el("auto").checked;
      notify.onchange = () => {
        if (notify.checked) events.add(id); else events.delete(id);
        render();
        el("dot-"+id)?.focus({preventScroll:true});
      };
      const eventLabel = document.createElement("label");
      eventLabel.append(notify,"События Dot");
      if (state.dot.subscriptions?.[id]) meta.textContent += " · Подписок: "+state.dot.subscriptions[id];
      label.append(eventLabel);
    }
    rows.append(label);
  }
  if (!rows.children.length) rows.textContent = "Нет подходящих чатов";
  el("shared").setAttribute("aria-pressed", shared);
  el("all").setAttribute("aria-pressed", !shared);
  const sameEvents = events.size === state.events.length && state.events.every(id => events.has(id));
  el("save").disabled = sameEvents && !state.warning && el("auto").checked === state.auto && selected.size === state.selected.length && state.selected.every(id => selected.has(id));
  el("sync").disabled = !el("save").disabled || !state.selected.length;
  el("clear").disabled = !selected.size;
  el("dotStatus").hidden = state.personal;
  if (!state.personal) {
    const n = Object.values(state.dot.subscriptions || {}).reduce((a,b)=>a+b,0);
    const connection = state.mobile ? "Запуск вручную из терминала" : state.demo ? "Демо" : !state.dot.configured ? "Туннель не настроен" : state.dot.ready ? "Туннель подключён" : "Туннель не готов";
    el("dotStatus").textContent = !el("auto").checked ? "Для событий включите автообновление" :
      connection + " · Подписок: " + n + (events.size && !state.mobile && !state.dot.configured && !state.demo ? ". После сохранения запустите мастер подключения Dot" : "");
  }
  el("status").textContent = (saved ? "Сохранено · " : "") + "Выбрано " + selected.size;
}

async function start() {
  state = await request("/state");
  selected = new Set(state.selected);
  events = new Set(state.events);
  el("account").textContent = state.demo ? "Демо · без записи" : "Аккаунт " + state.account;
  if (state.mobile) {
    document.querySelector("#local label small").textContent = "После сохранения запустите mobile-run в терминале. При закрытии процесса обновления прекратятся.";
  }
  if (state.personal) {
    document.querySelector("h1").textContent = "Какие чаты подключить к облаку?";
    document.querySelector("p").textContent = "Выберите до 30 чатов. Названия и ID появятся в Cloudflare. История и события включаются отдельно в облачной панели.";
    document.querySelector("main > small").textContent = "Сохраните выбор и вернитесь в Терминал. Локальные разрешения останутся прежними.";
  }
  el("local").hidden = state.personal;
  el("refresh").hidden = state.demo;
  el("auto").checked = state.auto;
  el("auto").onchange = () => {
    if (!el("auto").checked) events.clear();
    render();
  };
  el("last").textContent = state.finished ? "Последний запуск · " + new Date(state.finished*1000).toLocaleString("ru-RU") : "Ещё не обновлялось";
  el("sync").onclick = async () => {
    el("sync").disabled = true;
    el("last").textContent = "Обновление…";
    try {el("last").textContent = (await request("/sync")).message}
    catch {el("last").textContent = "Не удалось обновить"}
    finally {render()}
  };
  el("search").oninput = () => render();
  el("all").onclick = () => {shared = false; render()};
  el("shared").onclick = () => {shared = true; render()};
  el("clear").onclick = () => {selected.clear(); events.clear(); render()};
  el("save").onclick = async () => {
    if (state.personal && (selected.size > 30 || !selected.size)) {
      el("status").textContent = "Выберите от 1 до 30 чатов";
      return;
    }
    if (state.events.some(id=>!events.has(id)) && !state.demo && !confirm("Удалить подписки и очередь чатов с отключёнными событиями?")) return;
    el("save").disabled = true;
    try {
      state = await request("/save", {ids: [...selected], events: [...events], auto: el("auto").checked, revision: state.revision});
      render(true);
      if (state.warning) el("status").textContent = state.warning;
      if (!state.demo && !state.personal) el("last").textContent = !selected.size ? "Нет выбранных чатов" : state.auto && !state.warning ? (state.mobile ? "Нужен запуск mobile-run" : "Автообновление включено") : "Ручной режим";
      if (state.personal) {
        document.querySelector("section").inert = true;
        el("status").textContent = "Готово. Вернитесь в Терминал";
      }
    } catch {el("status").textContent = "Ошибка сохранения. Перезапустите настройки."}
  };
  render();
  if (!state.demo && !state.personal) {
    setInterval(async () => {
      if (document.hidden || !el("save").disabled) return;
      try {
        const next = await request("/state");
        if (next.revision === state.revision && JSON.stringify(next.dot) !== JSON.stringify(state.dot)) {
          state.dot = next.dot;
          render();
        }
      } catch {}
    }, 10000);
  }
}
start().catch(() => el("status").textContent = "Перезапустите панель настроек.");
