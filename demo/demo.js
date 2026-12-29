"use strict";
// Uygulamanın ekranı hiç değişmez: yalnızca /api istekleri sunucu yerine tarayıcıdaki Python'a gider.
{
  const worker = new Worker("./worker.mjs", { type: "module" }), waiting = new Map();
  let next = 0, keys = null;
  const box = el("section", null, { className: "card stack" }), row = el("div", null, { className: "row" });
  const info = el("p", "Hazırlanıyor. İlk açılışta yaklaşık 15 MB iner, birkaç saniye sürebilir.", { className: "muted" });
  info.setAttribute("role", "status");
  const text = el("p", "Canlı demo. Müşteri ve mevduat verisi uydurmadır, yatırım tavsiyesi değildir. Program tümüyle senin tarayıcında çalışır: "
    + "girdiklerin hiçbir yere gönderilmez, kimse senin ekranını göremez veya bozamaz. Sayfayı yenileyince her şey sıfırlanır. ");
  text.append(el("a", "Kaynak kod", { href: "https://github.com/ozgur-yilmazz/mevduat-karar-destek", target: "_blank", rel: "noopener noreferrer" }));
  const enter = role => { $("key").value = keys[role]; $("login").requestSubmit();
    info.textContent = role === "analist" ? "Analist rolündesin: öneri hesapla, sonra onaylayan rolüne geçip karar ver."
      : "Onaylayan rolündesin: analistin hesapladığı öneriyi onayla veya reddet. Kendi önerini onaylayamazsın."; };
  const buttons = [["analist", "Analist olarak gir"], ["onaylayan", "Onaylayan olarak gir"]].map(([role, label]) =>
    el("button", label, { className: "main", type: "button", disabled: true, onclick: () => enter(role) }));
  row.append(...buttons); box.append(text, row, info); $("error").before(box); $("login").hidden = true;

  worker.onmessage = ({ data }) => {
    if (data.keys) { keys = data.keys; buttons.forEach(b => { b.disabled = false; }); info.textContent = "Hazır. Bir rol seç."; }
    else if (data.failed) { console.error(data.failed); info.textContent = "Demo bu tarayıcıda açılamadı. Güncel bir Chrome, Edge, Firefox veya Safari ile dene."; }
    else { waiting.get(data.id)(new Response(data.body, { status: data.status })); waiting.delete(data.id); }
  };
  worker.onerror = () => { info.textContent = "Demo bu tarayıcıda açılamadı. Güncel bir Chrome, Edge, Firefox veya Safari ile dene."; };
  window.fetch = (path, { method = "GET", headers = {}, body = null } = {}) => new Promise(done => {
    waiting.set(++next, done); worker.postMessage({ id: next, method, path, key: headers["X-API-Key"] || "", body }); });
}
