"use strict";
// Arayüz servislere doğrudan erişmez; tek adres API Gateway'dir (Kong, 8000 portu).
const API = `${location.protocol === "file:" ? "http:" : location.protocol}//${location.hostname || "localhost"}:8000`;

const FINAL_STATES = ["CONFIRMED", "CANCELLED", "USED", "REFUNDED"];
const STATUS_TR = {
  PENDING: "Bekliyor", SEAT_RESERVED: "Kontenjan ayrıldı", CONFIRMED: "Onaylandı",
  CANCELLED: "İptal edildi", USED: "Kullanıldı", REFUNDED: "İade edildi",
  ACTIVE: "Aktif", COMPLETED: "Tamamlandı", SUCCEEDED: "Başarılı", FAILED: "Başarısız",
};
const FAILURE_TR = {
  PAYMENT_DECLINED: "Ödeme reddedildi", SEAT_UNAVAILABLE: "Kontenjan dolu",
  EVENT_NOT_ACTIVE: "Etkinlik satışa kapalı", EVENT_NOT_FOUND: "Etkinlik bulunamadı",
  MESSAGING_UNAVAILABLE: "Mesaj kuyruğuna ulaşılamadı",
};

const state = { token: sessionStorage.getItem("token"), user: null, view: "events", page: 1, events: {} };
const $ = (selector) => document.querySelector(selector);

// ---------- Yardımcılar ----------

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
const badge = (status) => `<span class="badge ${esc(status)}">${esc(STATUS_TR[status] || status)}</span>`;
const money = (n) => `${Number(n).toFixed(2)} TL`;
const when = (iso) => new Date(iso).toLocaleString("tr-TR", { dateStyle: "medium", timeStyle: "short" });
const clock = (iso) => new Date(iso).toLocaleTimeString("tr-TR");
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

let toastTimer;
function toast(message, isError = false) {
  const el = $("#toast");
  el.textContent = message;
  el.className = isError ? "error" : "";
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 6000);
}

function parseJwt(token) {
  try {
    const payload = token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/");
    return JSON.parse(decodeURIComponent(escape(atob(payload))));
  } catch { return null; }
}

/** Gateway'e istek atar. Hata cevabı RFC 7807 (problem+json) formatındadır. */
async function api(method, path, body, extraHeaders = {}) {
  const headers = { Accept: "application/json", ...extraHeaders };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  let response;
  try {
    response = await fetch(API + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new Error("API Gateway'e ulaşılamıyor (localhost:8000). Sistem çalışıyor mu?");
  }
  const text = await response.text();
  const data = text ? JSON.parse(text) : null;
  if (!response.ok) {
    if (response.status === 401 && state.token) logout(false);
    const fields = (data?.errors || []).map((e) => `${e.field}: ${e.message}`).join("; ");
    const error = new Error([data?.detail || data?.title || data?.message || `HTTP ${response.status}`, fields]
      .filter(Boolean).join(" — "));
    error.status = response.status;
    error.correlationId = data?.correlationId || response.headers.get("X-Correlation-ID");
    throw error;
  }
  return { data, correlationId: response.headers.get("X-Correlation-ID") };
}

function fail(error) {
  toast(`${error.message}${error.correlationId ? ` (korelasyon: ${error.correlationId})` : ""}`, true);
}

function table(headers, rows, empty = "Kayıt yok.") {
  if (!rows.length) return `<p class="muted">${empty}</p>`;
  return `<div class="table-wrap"><table><thead><tr>${headers.map((h) => `<th>${h}</th>`).join("")}</tr></thead>
    <tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

function timeline(ticket) {
  return `<ul class="timeline">${(ticket.history || []).map((h) => {
    const cls = h.status === "CANCELLED" || /reddedildi|ayrılamadı/i.test(h.reason || "") ? "bad"
      : ["CONFIRMED", "USED", "REFUNDED"].includes(h.status) ? "ok" : "";
    return `<li class="${cls}">${badge(h.status)} ${esc(h.reason || "")}<time>${clock(h.at)}</time></li>`;
  }).join("")}</ul>`;
}

// ---------- Oturum ----------

function setSession(token) {
  state.token = token;
  if (token) sessionStorage.setItem("token", token); else sessionStorage.removeItem("token");
  const claims = token ? parseJwt(token) : null;
  state.user = claims ? { id: Number(claims.sub), email: claims.email, role: claims.role } : null;
}

function logout(notify = true) {
  setSession(null);
  if (notify) toast("Çıkış yapıldı.");
  show("events");
}

function renderHeader() {
  const items = [["events", "Etkinlikler"]];
  if (state.user) items.push(["tickets", state.user.role === "ADMIN" ? "Biletler" : "Biletlerim"]);
  if (state.user?.role === "ADMIN") items.push(["admin", "Yönetim"]);
  if (!state.user) items.push(["auth", "Giriş / Kayıt"]);
  $("#nav").innerHTML = items.map(([view, label]) =>
    `<button data-view="${view}" class="${state.view === view ? "active" : ""}">${label}</button>`).join("");
  $("#user-box").innerHTML = state.user
    ? `<span>${esc(state.user.email)} <span class="badge">${esc(state.user.role)}</span></span>
       <button class="secondary small" id="logout">Çıkış</button>`
    : "";
}

function show(view) {
  if (view === "admin" && state.user?.role !== "ADMIN") view = "events";
  if (view === "tickets" && !state.user) view = "auth";
  state.view = view;
  for (const name of ["auth", "events", "tickets", "admin"]) $(`#view-${name}`).hidden = name !== view;
  renderHeader();
  ({ events: loadEvents, tickets: loadTickets, admin: loadAdmin }[view] || (() => {}))();
}

// ---------- Etkinlikler ----------

async function loadEvents() {
  try {
    const { data } = await api("GET", `/api/v2/events?page=${state.page}&size=6`);
    data.items.forEach((e) => { state.events[e.id] = e; });
    const canBuy = state.user?.role === "STUDENT";
    $("#event-list").innerHTML = data.items.map((e) => `
      <div class="card event-card">
        <h3>${esc(e.title)} ${e.status !== "ACTIVE" ? badge(e.status) : ""}</h3>
        <p class="muted">${esc(e.description)}</p>
        <p class="meta">📍 ${esc(e.location)}</p>
        <p class="meta">🗓 ${when(e.startsAt)}</p>
        <p class="meta">Fiyat: <strong>${money(e.price)}</strong></p>
        <p class="meta">Kalan kontenjan: <strong>${e.remainingCapacity}</strong> / ${e.capacity}</p>
        <div class="row">
          ${e.status !== "ACTIVE" ? `<span class="muted">Satışa kapalı</span>`
            : e.remainingCapacity <= 0 ? `<span class="badge CANCELLED">Kontenjan dolu</span>`
            : canBuy ? `<button data-buy="${e.id}">Bilet Al</button>`
            : state.user ? `<span class="muted">Bilet almak için öğrenci hesabı gerekir.</span>`
            : `<button class="secondary" data-view="auth">Bilet almak için giriş yapın</button>`}
        </div>
      </div>`).join("") || `<p class="muted">Henüz etkinlik yok.</p>`;
    $("#event-pager").innerHTML = data.totalPages > 1 ? `
      <button class="secondary small" data-page="${data.page - 1}" ${data.page <= 1 ? "disabled" : ""}>‹ Önceki</button>
      <span class="muted">Sayfa ${data.page} / ${data.totalPages} (${data.totalItems} etkinlik)</span>
      <button class="secondary small" data-page="${data.page + 1}" ${data.page >= data.totalPages ? "disabled" : ""}>Sonraki ›</button>` : "";
  } catch (error) { fail(error); }
}

function openPurchase(eventId) {
  const event = state.events[eventId];
  const panel = $("#purchase-panel");
  panel.dataset.eventId = eventId;
  panel.hidden = false;
  $("#purchase-title").textContent = `Bilet Satın Al — ${event.title} (${money(event.price)})`;
  $("#saga-tracker").innerHTML = "";
  $("#purchase-form").hidden = false;
  $("#purchase-form button[type=submit]").disabled = false;
  panel.scrollIntoView({ behavior: "smooth" });
}

/** Saga asenkron yürür: 202 ile PENDING bilet gelir, sonuç bilet sorgulanarak izlenir. */
async function trackTicket(ticketId, target, correlationId, isDone = (t) => FINAL_STATES.includes(t.status)) {
  for (let i = 0; i < 60; i++) {
    const { data: ticket } = await api("GET", `/api/v1/tickets/${ticketId}`);
    const done = isDone(ticket);
    let result = `<div class="result wait">İşlem sürüyor… (${esc(STATUS_TR[ticket.status])})</div>`;
    if (done && ticket.status === "CONFIRMED") {
      result = `<div class="result ok">✔ Bilet onaylandı. Bilet no: #${ticket.id}</div>`;
    } else if (done && ticket.status === "CANCELLED") {
      const reason = FAILURE_TR[ticket.failureReason] || ticket.failureReason || "bilinmiyor";
      const undone = ticket.failureReason === "PAYMENT_DECLINED"
        ? " Ayrılan kontenjan geri verildi (telafi), sizden ücret alınmadı." : " Sizden ücret alınmadı.";
      result = `<div class="result bad">✖ İşlem başarısız oldu ve geri alındı. Neden: ${esc(reason)}.${undone}</div>`;
    } else if (done && ticket.status === "REFUNDED") {
      result = `<div class="result ok">✔ Bilet iptal edildi; ödeme ve kontenjan iade edildi.</div>`;
    }
    target.innerHTML = `${result}${timeline(ticket)}
      <p class="muted">Bilet #${ticket.id}${correlationId ? ` · Korelasyon ID: <code>${esc(correlationId)}</code>` : ""}</p>`;
    if (done) return ticket;
    await sleep(600);
  }
  target.insertAdjacentHTML("afterbegin", `<div class="result bad">Sonuç beklenenden uzun sürdü; "Biletlerim" ekranından takip edebilirsiniz.</div>`);
  return null;
}

async function submitPurchase(form) {
  const panel = $("#purchase-panel");
  const submit = form.querySelector("button[type=submit]");
  submit.disabled = true;
  const tracker = $("#saga-tracker");
  tracker.innerHTML = `<div class="result wait">Talep gönderiliyor…</div>`;
  try {
    const { data: ticket, correlationId } = await api("POST", "/api/v1/tickets", {
      eventId: Number(panel.dataset.eventId),
      card: { number: form.number.value.trim(), holder: form.holder.value.trim() },
    }, { "Idempotency-Key": crypto.randomUUID() });
    form.hidden = true;
    await trackTicket(ticket.id, tracker, correlationId);
    loadEvents();
  } catch (error) {
    tracker.innerHTML = `<div class="result bad">✖ ${esc(error.message)}</div>`;
    submit.disabled = false;
  }
}

// ---------- Biletler ----------

async function eventTitle(eventId) {
  if (!state.events[eventId]) {
    try { state.events[eventId] = (await api("GET", `/api/v1/events/${eventId}`)).data; } catch { return `#${eventId}`; }
  }
  return state.events[eventId].title;
}

async function loadTickets() {
  try {
    const { data: tickets } = await api("GET", "/api/v1/tickets");
    const titles = {};
    for (const id of new Set(tickets.map((t) => t.eventId))) titles[id] = await eventTitle(id);
    $("#ticket-list").innerHTML = tickets.map((t) => `
      <div class="card" style="margin-bottom:10px" id="ticket-${t.id}">
        <div class="row">
          <strong>#${t.id} — ${esc(titles[t.eventId])}</strong> ${badge(t.status)}
          <span class="muted">${money(t.price)} · ${when(t.createdAt)}${state.user.role === "ADMIN" ? ` · kullanıcı #${t.userId}` : ""}</span>
          ${t.failureReason ? `<span class="muted">Neden: ${esc(FAILURE_TR[t.failureReason] || t.failureReason)}</span>` : ""}
          ${t.status === "CONFIRMED" && t.userId === state.user.id ? `<button class="danger small" data-cancel-ticket="${t.id}">İptal Et ve İade Al</button>` : ""}
        </div>
        <div class="track">${timeline(t)}</div>
      </div>`).join("") || `<p class="muted">Henüz biletiniz yok. "Etkinlikler" ekranından bilet alabilirsiniz.</p>`;
  } catch (error) { fail(error); }
}

async function cancelTicket(ticketId, button) {
  if (!confirm("Bilet iptal edilip ödeme iade edilsin mi?")) return;
  button.disabled = true;
  try {
    const { correlationId } = await api("POST", `/api/v1/tickets/${ticketId}/cancel`);
    await trackTicket(ticketId, $(`#ticket-${ticketId} .track`), correlationId, (t) => t.status === "REFUNDED");
    loadTickets();
  } catch (error) { fail(error); button.disabled = false; }
}

// ---------- Yönetim ----------

async function loadAdmin() {
  try {
    const [events, tickets, payments, users, settings] = await Promise.all([
      api("GET", "/api/v2/events?size=100"), api("GET", "/api/v1/tickets"), api("GET", "/api/v1/payments"),
      api("GET", "/api/v1/users"), api("GET", "/api/v1/payment-settings"),
    ]);
    events.data.items.forEach((e) => { state.events[e.id] = e; });

    $("#admin-events").innerHTML = table(
      ["#", "Başlık", "Başlangıç", "Fiyat", "Ayrılan / Kapasite", "Durum", ""],
      events.data.items.map((e) => [e.id, esc(e.title), when(e.startsAt), money(e.price),
        `${e.reservedSeats} / ${e.capacity}`, badge(e.status),
        e.status === "ACTIVE" ? `<button class="secondary small" data-edit-event="${e.id}">Düzenle</button>
          <button class="danger small" data-cancel-event="${e.id}">İptal Et</button>` : ""]));

    $("#admin-tickets").innerHTML = table(
      ["#", "Kullanıcı", "Etkinlik", "Tutar", "Durum", "Neden", ""],
      tickets.data.map((t) => [t.id, `#${t.userId}`, esc(state.events[t.eventId]?.title || `#${t.eventId}`), money(t.price),
        badge(t.status), esc(FAILURE_TR[t.failureReason] || t.failureReason || ""),
        t.status === "CONFIRMED" ? `<button class="small" data-checkin="${t.id}">Giriş Yaptır</button>` : ""]));

    $("#admin-payments").innerHTML = table(
      ["#", "Bilet", "Kullanıcı", "Tutar", "Kart", "Durum", "Neden", "Tarih"],
      payments.data.map((p) => [p.id, `#${p.ticketId}`, `#${p.userId}`, `${Number(p.amount).toFixed(2)} ${esc(p.currency)}`,
        `•••• ${esc(p.cardLast4)}`, badge(p.status), esc(FAILURE_TR[p.failureReason] || p.failureReason || ""), when(p.createdAt)]));

    $("#admin-users").innerHTML = table(["#", "E-posta", "Ad Soyad", "Rol"],
      users.data.map((u) => [u.id, esc(u.email), esc(u.fullName), `<span class="badge">${esc(u.role)}</span>`]));

    const form = $("#settings-form");
    form.forceFailure.checked = settings.data.forceFailure;
    form.processingDelayMs.value = settings.data.processingDelayMs;
  } catch (error) { fail(error); }
}

function resetEventForm() {
  const form = $("#event-form");
  form.reset();
  form.elements.id.value = "";
  $("#event-form-title").textContent = "Yeni Etkinlik";
}

function editEvent(eventId) {
  const event = state.events[eventId];
  const form = $("#event-form");
  form.elements.id.value = event.id;
  form.elements.title.value = event.title;
  form.description.value = event.description || "";
  form.location.value = event.location;
  const local = new Date(new Date(event.startsAt).getTime() - new Date().getTimezoneOffset() * 60000);
  form.startsAt.value = local.toISOString().slice(0, 16);
  form.capacity.value = event.capacity;
  form.price.value = event.price;
  $("#event-form-title").textContent = `Etkinliği Düzenle (#${event.id})`;
  form.scrollIntoView({ behavior: "smooth" });
}

// ---------- Olay bağlama ----------

document.addEventListener("click", async (e) => {
  const el = e.target.closest("button");
  if (!el) return;
  const d = el.dataset;
  try {
    if (d.view) show(d.view);
    else if (el.id === "logout") logout();
    else if (d.page) { state.page = Number(d.page); loadEvents(); }
    else if (d.buy) openPurchase(d.buy);
    else if (el.id === "purchase-close") $("#purchase-panel").hidden = true;
    else if (el.id === "tickets-refresh") loadTickets();
    else if (d.cancelTicket) await cancelTicket(d.cancelTicket, el);
    else if (el.id === "event-form-reset") resetEventForm();
    else if (d.editEvent) editEvent(d.editEvent);
    else if (d.cancelEvent) {
      if (!confirm("Etkinlik iptal edilsin mi? Onaylı biletler iade edilir.")) return;
      await api("POST", `/api/v1/events/${d.cancelEvent}/cancel`);
      toast("Etkinlik iptal edildi; biletler iade sürecine alındı.");
      setTimeout(loadAdmin, 1500);
    } else if (d.checkin) {
      await api("POST", `/api/v1/tickets/${d.checkin}/check-in`);
      toast(`Bilet #${d.checkin} kullanıldı olarak işaretlendi.`);
      loadAdmin();
    }
  } catch (error) { fail(error); }
});

$("#login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target;
  try {
    const { data } = await api("POST", "/api/v1/auth/login", { email: form.email.value, password: form.password.value });
    setSession(data.accessToken);
    form.reset();
    toast(`Hoş geldiniz, ${state.user.email}`);
    show(state.user.role === "ADMIN" ? "admin" : "events");
  } catch (error) { fail(error); }
});

$("#register-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target;
  try {
    const body = { fullName: form.fullName.value, email: form.email.value, password: form.password.value };
    await api("POST", "/api/v1/auth/register", body);
    const { data } = await api("POST", "/api/v1/auth/login", { email: body.email, password: body.password });
    setSession(data.accessToken);
    form.reset();
    toast("Kayıt başarılı, giriş yapıldı.");
    show("events");
  } catch (error) { fail(error); }
});

$("#purchase-form").addEventListener("submit", (e) => { e.preventDefault(); submitPurchase(e.target); });

$("#event-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target;
  const body = {
    title: form.elements.title.value, description: form.description.value, location: form.location.value,
    startsAt: new Date(form.startsAt.value).toISOString(),
    capacity: Number(form.capacity.value), price: Number(form.price.value),
  };
  try {
    if (form.elements.id.value) await api("PUT", `/api/v1/events/${form.elements.id.value}`, body);
    else await api("POST", "/api/v1/events", body);
    toast(form.elements.id.value ? "Etkinlik güncellendi." : "Etkinlik oluşturuldu.");
    resetEventForm();
    loadAdmin();
  } catch (error) { fail(error); }
});

$("#settings-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const form = e.target;
  try {
    await api("PUT", "/api/v1/payment-settings", {
      forceFailure: form.forceFailure.checked, processingDelayMs: Number(form.processingDelayMs.value),
    });
    toast(form.forceFailure.checked ? "Ayar kaydedildi: tüm ödemeler reddedilecek." : "Ayar kaydedildi: ödemeler normal işlenecek.");
  } catch (error) { fail(error); }
});

// ---------- Başlangıç ----------
$("#api-base").textContent = API;
setSession(state.token);
show("events");
