// Runs in front of every request on Cloudflare Pages (free plan, no card).
// 1. Password-protects the whole site. Set SITE_USER and SITE_PASSWORD in the
//    Pages project: Settings > Variables and Secrets. More logins: add
//    SITE_USER_2 + SITE_PASSWORD_2, SITE_USER_3 + SITE_PASSWORD_3, and so on.
// 2. /api/backup: keeps a copy of each login's study data (done ticks, to-do,
//    study time) for javascripts/backup.js. Needs a KV namespace bound as BACKUP
//    in the Pages project: Settings > Bindings.
// 3. /api/pm: the summary `pm stats --push` sends from the laptop, drawn by javascripts/pmstats.js on
//    /stats/. Same KV namespace, its own key, so it can never overwrite the backup.
// 4. /api/pm-inbox: tasks and time sent from the home page's Planner box (javascripts/pmhome.js) for
//    the laptop to pick up (`pm inbox`). Its own key again: the site writes pm-inbox:, the laptop pm:.
// 5. /api/versus: the study scoreboard (`pm versus`). Each player's laptop PUTs its own card (numbers per day)
//    under versus:<login> and GETs everyone's. Friends get a scoreboard-only login, VERSUS_USER + VERSUS_PASSWORD
//    (more: VERSUS_USER_2 + VERSUS_PASSWORD_2, ...): it opens /api/versus and nothing else on the site.
export async function onRequest({ request, next, env }) {
  const logins = Object.keys(env).filter(k => k.startsWith("SITE_USER"))
    .map(k => [env[k], env["SITE_PASSWORD" + k.slice("SITE_USER".length)]])
    .filter(([user, password]) => user && password);
  if (!logins.length) {
    return request.headers.get("Accept")?.includes("text/html") ? setupPage(env)
      : new Response("Site login is not configured yet.", { status: 503 });
  }
  const auth = request.headers.get("Authorization") || "";
  const basic = s => "Basic " + btoa(String.fromCharCode(...new TextEncoder().encode(s)));  // UTF-8, as browsers send it
  const login = logins.find(([user, password]) => auth === basic(`${user}:${password}`));
  const path = new URL(request.url).pathname;
  if (path === "/api/versus") {
    const names = logins.map(([user]) => user);
    const guests = [];  // a guest can't take a site login's name, or another guest's: the first one keeps it
    for (const k of Object.keys(env).filter(k => k.startsWith("VERSUS_USER")).sort()) {
      const user = env[k], password = env["VERSUS_PASSWORD" + k.slice("VERSUS_USER".length)];
      if (user && password && !names.includes(user)) { names.push(user); guests.push([user, password]); }
    }
    const player = login || guests.find(([user, password]) => auth === basic(`${user}:${password}`));
    if (player) return versus(request, env, player[0], names);
  }
  if (!login) {
    return new Response("Login required", {
      status: 401,
      headers: { "WWW-Authenticate": 'Basic realm="My Notes", charset="UTF-8"' },
    });
  }
  if (path === "/api/backup") return store(request, env, "backup:" + login[0], 5_000_000);  // one copy per login
  if (path === "/api/pm") return store(request, env, "pm:" + login[0], 1_000_000);
  if (path === "/api/pm-inbox") return store(request, env, "pm-inbox:" + login[0], 100_000);
  const page = await next();
  const res = new Response(page.body, page);  // a copy: the original's headers can't be changed
  res.headers.set("X-Frame-Options", "SAMEORIGIN");
  return res;
}

// Shown instead of every page until a login exists. It says which names are set, never a value.
function setupPage(env) {
  const step = (done, title, how) => `<li class="${done ? "done" : ""}"><b>${done ? "✓" : "○"} ${title}</b>${done ? "" : `<p>${how}</p>`}</li>`;
  const where = "Cloudflare dashboard → Workers &amp; Pages → your project → Settings";
  const user = !!env.SITE_USER, password = !!env.SITE_PASSWORD;
  const missing = [user ? "" : "<code>SITE_USER</code>", password ? "" : "<code>SITE_PASSWORD</code>"].filter(Boolean).join(" and ");
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark"><title>Finish setting up</title><style>
body{font:1rem/1.5 system-ui,sans-serif;max-width:38rem;margin:3rem auto;padding:0 1.2rem}ul{list-style:none;padding:0}li{margin:0 0 1rem}
.done{opacity:.6}p{margin:.3rem 0 0 1.4rem}code{background:#8883;padding:.1em .3em;border-radius:4px}</style></head><body>
<h1>Almost there</h1><p style="margin:0 0 1.5rem">Your site is online. It stays closed until it has a login:</p><ul>
${step(true, "The site is built", "")}
${step(false, "Add your login", `${where} → Variables and Secrets: add ${missing || "the login"} for the production environment. Choose the type “Secret” for the password.`)}
${step(!!env.BACKUP, "Link the storage", `Workers &amp; Pages → KV → Create a namespace. Then ${where} → Bindings → Add → KV namespace, with the variable name <code>BACKUP</code>.`)}
${step(false, "Deploy once more", "Deployments → the latest one → Retry deployment. New settings only count from the next deployment.")}
</ul></body></html>`;
  return new Response(html, { status: 503, headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store" } });
}

async function store(request, env, key, max) {  // one JSON object per key: GET it, or PUT a new one
  if (!env.BACKUP) return new Response("Storage is not linked yet.", { status: 503 });
  if (request.method === "GET") {
    return new Response(await env.BACKUP.get(key) ?? "null",
      { headers: { "Content-Type": "application/json", "Cache-Control": "no-store" } });
  }
  if (request.method !== "PUT") return new Response("Use GET or PUT", { status: 405 });
  const body = await request.text();
  if (body.length > max) return new Response("Too large", { status: 413 });
  try {
    const data = JSON.parse(body);
    if (!data || typeof data !== "object" || Array.isArray(data)) throw new Error();
  } catch {
    return new Response("Must be a JSON object", { status: 400 });
  }
  await env.BACKUP.put(key, body);
  return new Response(null, { status: 204 });
}

async function versus(request, env, you, names) {  // PUT: your own card, never anyone else's. GET: every player's card
  if (request.method !== "GET") return store(request, env, "versus:" + you, 100_000);
  if (!env.BACKUP) return new Response("Storage is not linked yet.", { status: 503 });
  const cards = {};
  for (const name of names) {
    const text = await env.BACKUP.get("versus:" + name);
    try { if (text) cards[name] = JSON.parse(text); } catch { /* a card that isn't JSON is left out */ }
  }
  return new Response(JSON.stringify({ you, cards }),
    { headers: { "Content-Type": "application/json", "Cache-Control": "no-store" } });
}
