"use strict";
// Uygulamanın ekranı değişmez: yalnızca /api istekleri sunucu yerine tarayıcıdaki Python'a gider.
Object.assign(EN, {
  "Canlı demo. Müşteri ve mevduat verisi uydurmadır, yatırım tavsiyesi değildir. Program tümüyle senin tarayıcında çalışır: girdiklerin hiçbir yere gönderilmez, kimse senin ekranını göremez veya bozamaz. Sayfayı yenileyince her şey sıfırlanır.": "Live demo. Customer and deposit data is made up; this is not investment advice. The program runs entirely in your browser: nothing you enter is sent anywhere, and nobody can see or change your screen. Reloading the page resets everything.",
  "Kaynak kod": "Source code",
  "Analist olarak gir": "Enter as analyst",
  "Onaylayan olarak gir": "Enter as approver",
  "Hazırlanıyor. İlk açılışta yaklaşık 15 MB iner, birkaç saniye sürebilir.": "Getting ready. The first visit downloads about 15 MB and may take a few seconds.",
  "Hazır. Bir rol seç.": "Ready. Pick a role.",
  "Demo bu tarayıcıda açılamadı. Güncel bir Chrome, Edge, Firefox veya Safari ile dene.": "The demo could not start in this browser. Try a current Chrome, Edge, Firefox or Safari.",
  "Analist rolündesin: öneri hesapla, sonra onaylayan rolüne geçip karar ver.": "You are the analyst: calculate a recommendation, then switch to the approver role to decide.",
  "Onaylayan rolündesin: analistin hesapladığı öneriyi onayla veya reddet. Kendi önerini onaylayamazsın.": "You are the approver: approve or reject the analyst's recommendation. You cannot approve your own."
});
{
  const worker = new Worker("./worker.mjs", { type: "module" }), waiting = new Map();
  let next = 0, keys = null, state = "loading";
  const box = el("section", null, { className: "card stack" }), row = el("div", null, { className: "row" });
  const info = el("p", null, { className: "muted" }), text = el("p"), about = el("span");
  const source = el("a", null, { href: "https://github.com/ozgur-yilmazz/deposit-pricing-decision-support", target: "_blank", rel: "noopener noreferrer" });
  info.setAttribute("role", "status");
  const buttons = ["analist", "onaylayan"].map(role => el("button", null, { className: "main", type: "button", disabled: true,
    onclick: () => { $("key").value = keys[role]; $("login").requestSubmit(); show(role); } }));
  text.append(about, " ", source); row.append(...buttons); box.append(text, row, info); $("error").before(box); $("login").hidden = true;

  function show(now = state) {
    state = now;
    about.textContent = T("Canlı demo. Müşteri ve mevduat verisi uydurmadır, yatırım tavsiyesi değildir. Program tümüyle senin tarayıcında çalışır: girdiklerin hiçbir yere gönderilmez, kimse senin ekranını göremez veya bozamaz. Sayfayı yenileyince her şey sıfırlanır.");
    source.textContent = T("Kaynak kod");
    buttons[0].textContent = T("Analist olarak gir"); buttons[1].textContent = T("Onaylayan olarak gir");
    info.textContent = { loading: T("Hazırlanıyor. İlk açılışta yaklaşık 15 MB iner, birkaç saniye sürebilir."), ready: T("Hazır. Bir rol seç."),
      failed: T("Demo bu tarayıcıda açılamadı. Güncel bir Chrome, Edge, Firefox veya Safari ile dene."),
      analist: T("Analist rolündesin: öneri hesapla, sonra onaylayan rolüne geçip karar ver."),
      onaylayan: T("Onaylayan rolündesin: analistin hesapladığı öneriyi onayla veya reddet. Kendi önerini onaylayamazsın.") }[state];
  }
  redraw.push(show); show();

  worker.onmessage = ({ data }) => {
    if (data.keys) { keys = data.keys; buttons.forEach(b => { b.disabled = false; }); show("ready"); }
    else if (data.failed) { console.error(data.failed); show("failed"); }
    else { waiting.get(data.id)(new Response(data.body, { status: data.status })); waiting.delete(data.id); }
  };
  worker.onerror = () => show("failed");
  window.fetch = (path, { method = "GET", headers = {}, body = null } = {}) => new Promise(done => {
    waiting.set(++next, done); worker.postMessage({ id: next, method, path, key: headers["X-API-Key"] || "", body }); });
}
