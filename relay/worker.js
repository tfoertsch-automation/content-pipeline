// Bitey Telegram-Relay (Cloudflare Worker, Gratis-Tarif). Deploy: Cloudflare holt den Code aus relay/ bei jedem Push.
// Schaut jede Minute, ob du dem Bot geantwortet hast, und startet dann sofort die Antwortprüfung
// in GitHub Actions. Liest nur, bestätigt nichts – die Pipeline holt und bestätigt die Nachrichten selbst.
// Secrets im Worker: TELEGRAM_BOT_TOKEN, GITHUB_TOKEN (fine-grained, nur dieses Repo, Contents: Read and write).
const REPO = "tfoertsch-automation/content-pipeline";

// Upload-Plan-Agent: zu den Upload-Zeiten (Berlin) und kurz nach Mitternacht den Plan neu rechnen + erinnern lassen
const PLAN_TIMES = ["00:05", "07:25", "07:55", "11:55", "15:55", "17:55"];

function berlinHM() {
  const p = new Intl.DateTimeFormat("de-DE", { timeZone: "Europe/Berlin", hour: "2-digit", minute: "2-digit", hour12: false })
    .formatToParts(new Date());
  const v = (t) => (p.find((x) => x.type === t) || {}).value;
  return `${v("hour")}:${v("minute")}`;
}

async function dispatch(env, type) {
  return fetch(`https://api.github.com/repos/${REPO}/dispatches`, {
    method: "POST",
    headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: "application/vnd.github+json",
               "User-Agent": "bitey-relay", "Content-Type": "application/json" },
    body: JSON.stringify({ event_type: type, client_payload: { source: "relay" } }),
  });
}

async function planTick(env) {
  if (env.GITHUB_TOKEN && PLAN_TIMES.includes(berlinHM())) await dispatch(env, "plan");
}

async function tick(env, force = false) {
  if (!env.TELEGRAM_BOT_TOKEN || !env.GITHUB_TOKEN) return "FEHLT: Secret TELEGRAM_BOT_TOKEN oder GITHUB_TOKEN";
  const r = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/getUpdates?timeout=0&limit=100`);
  const j = await r.json().catch(() => ({}));
  if (!j.ok) return "Telegram-Token falsch? (" + (j.description || r.status) + ")";
  if (!j.result.length && !force) return "keine neuen Nachrichten";
  const now = Date.now() / 1000;
  const date = (u) => (u.message || (u.callback_query || {}).message || {}).date || 0;
  const fresh = j.result.some((u) => now - date(u) < 75);          // neue Antwort -> sofort
  const stale = new Date().getUTCMinutes() % 15 === 0;               // Liegengebliebenes -> alle 15 Min.
  if (!fresh && !stale && !force) return "wartet";
  const g = await fetch(`https://api.github.com/repos/${REPO}/dispatches`, {
    method: "POST",
    headers: { Authorization: `Bearer ${env.GITHUB_TOKEN}`, Accept: "application/vnd.github+json",
               "User-Agent": "bitey-relay", "Content-Type": "application/json" },
    body: JSON.stringify({ event_type: "reply", client_payload: { source: "relay" } }),
  });
  const hint = { 204: "OK", 401: "GitHub-Token ungültig", 403: "GitHub-Token: Contents Read and write fehlt",
                 404: "GitHub-Token hat keinen Zugriff auf content-pipeline" }[g.status] || "";
  return `${j.result.length} Nachricht(en) · GitHub angestoßen: ${g.status} ${hint}`;
}

export default {
  async scheduled(event, env, ctx) { ctx.waitUntil(Promise.all([tick(env), planTick(env)])); },
  async fetch(req, env) { return new Response("Bitey-Relay: " + (await tick(env, true))); },  // Aufruf im Browser = Test
};

