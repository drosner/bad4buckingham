// POST /api/contact: the site's contact form (it replaced the WordPress/Elementor form).
// Validates the submission and hands it to the bad4buckingham-mailer Worker over a
// service binding (MAILER); that Worker holds the send_email binding, which Pages
// Functions cannot have, and sends it through Email Routing to the forwarding address.
// Answers with a redirect back to the form, ?sent=1 or ?sent=0, so it works without JS.

const MAX = { name: 200, email: 254, phone: 40, message: 5000 };

export async function onRequestPost({ request, env }) {
  const back = (ok) => Response.redirect(new URL(`/?sent=${ok ? 1 : 0}#Contact`, request.url).toString(), 303);
  let form;
  try {
    form = await request.formData();
  } catch {
    return back(false);
  }
  const get = (k) => String(form.get(k) ?? "").trim();
  // Honeypot: hidden from people, filled in by bots. Pretend it worked.
  if (get("company")) return back(true);

  const sub = {
    name: get("name").slice(0, MAX.name),
    email: get("email").slice(0, MAX.email),
    phone: get("phone").slice(0, MAX.phone),
    message: get("message").slice(0, MAX.message),
    sms_consent: get("sms_consent"),
    ip: request.headers.get("cf-connecting-ip") ?? "",
    country: request.cf?.country ?? "",
    user_agent: (request.headers.get("user-agent") ?? "").slice(0, 300),
    submitted_at: new Date().toISOString(),
  };
  if (!sub.name || !/^[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+$/.test(sub.email)) return back(false);

  try {
    const r = await env.MAILER.fetch("https://mailer/send", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(sub),
    });
    if (!r.ok) {
      console.error("mailer refused", r.status, await r.text());
      return back(false);
    }
  } catch (err) {
    console.error("mailer error", err);
    return back(false);
  }
  return back(true);
}

export function onRequest() {
  return new Response("method not allowed", { status: 405, headers: { allow: "POST" } });
}
