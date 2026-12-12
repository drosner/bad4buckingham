import { EmailMessage } from "cloudflare:email";

// Called by the bad4buckingham Pages project's /api/contact (service binding MAILER).
// Builds a plain-text email and sends it with the send_email binding to FORWARD_TO.
const b64 = (t) => {
  const bytes = new TextEncoder().encode(t);
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
};
const enc = (t) => `=?UTF-8?B?${b64(t)}?=`;
const oneLine = (v) => String(v ?? "").replace(/[\r\n]+/g, " ").trim();
const EMAIL_RE = /^[^\s@<>"]+@[^\s@<>"]+\.[^\s@<>"]+$/;

export default {
  async fetch(request, env) {
    if (request.method !== "POST") return new Response("method not allowed", { status: 405 });
    if (!env.FORWARD_TO) return new Response("FORWARD_TO not set", { status: 500 });
    const s = await request.json();
    const subject = `Website contact: ${oneLine(s.name).slice(0, 80) || "(no name)"}`;
    const body = [
      "New message from the contact form on bad4buckingham.com",
      "",
      `Name:    ${oneLine(s.name)}`,
      `Email:   ${oneLine(s.email)}`,
      `Phone:   ${oneLine(s.phone) || "(none)"}`,
      "",
      "Message:",
      String(s.message ?? "").trim() || "(none)",
      "",
      `SMS consent box: ${s.sms_consent ? "TICKED" : "not ticked"}`,
      ...(s.sms_consent ? [`Consent text shown: ${oneLine(s.sms_consent)}`] : []),
      "",
      `Submitted: ${oneLine(s.submitted_at)}  IP: ${oneLine(s.ip)}  Country: ${oneLine(s.country)}`,
      `Browser:   ${oneLine(s.user_agent)}`,
    ].join("\r\n");
    const replyTo = EMAIL_RE.test(oneLine(s.email)) ? oneLine(s.email) : null;
    const raw = [
      `From: ${enc("Bad4Buckingham website")} <${env.FROM}>`,
      `To: <${env.FORWARD_TO}>`,
      ...(replyTo ? [`Reply-To: <${replyTo}>`] : []),
      `Subject: ${enc(subject)}`,
      `Message-ID: <${crypto.randomUUID()}@bad4buckingham.com>`,
      `Date: ${new Date().toUTCString()}`,
      "MIME-Version: 1.0",
      "Content-Type: text/plain; charset=UTF-8",
      "Content-Transfer-Encoding: base64",
      "",
      b64(body).replace(/.{76}/g, "$&\r\n"),
    ].join("\r\n");
    try {
      await env.EMAIL.send(new EmailMessage(env.FROM, env.FORWARD_TO, raw));
    } catch (err) {
      return new Response(`send failed: ${err.message}`, { status: 502 });
    }
    return new Response("sent");
  },
};
