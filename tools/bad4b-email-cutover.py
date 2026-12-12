#!/usr/bin/env python3
"""bad4b-email-cutover.py: move bad4buckingham.com mail from Titan to Cloudflare Email
Routing the moment the zone goes active (i.e. after Dave switches the nameservers).

Runs every 5 minutes from a transient user timer (bad4b-email-cutover.timer). Until the
zone is active it does nothing. Then, once:
  1. deletes the TEMP Titan MX + SPF records that kept mail flowing to Titan,
  2. enables Email Routing (Cloudflare adds its own MX + SPF),
  3. checks routing reports enabled, Telegrams Dave, and stops its timer.
The info@ / dave@ forwarding rules were created 2026-12-12 and only start working here.
If enabling fails, it puts the Titan records back so mail never has nowhere to go.
"""
import json, subprocess, sys, urllib.request, urllib.error

ENV = "/home/drosner/dave-brain/.env"
ZONE = "005eb3252f831f58cc178bece12f5ed9"  # bad4buckingham.com
TEMP_TAG = "bad4b-email-cutover"
TITAN = [
    {"type": "MX", "name": "bad4buckingham.com", "content": "mx1.titan.email", "priority": 0},
    {"type": "MX", "name": "bad4buckingham.com", "content": "mx2.titan.email", "priority": 0},
    {"type": "TXT", "name": "bad4buckingham.com", "content": "v=spf1 include:spf.titan.email ~all"},
]


def env_get(key):
    val = ""
    for line in open(ENV):
        if line.startswith(key + "="):
            val = line.rstrip("\n").split("=", 1)[1]
    return val


TOKEN = env_get("CLOUDFLARE_API_TOKEN")


def cf(path, method="GET", body=None):
    req = urllib.request.Request(
        "https://api.cloudflare.com/client/v4" + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json",
                 "User-Agent": "dave-brain-cli"})
    try:
        return json.load(urllib.request.urlopen(req, timeout=30))
    except urllib.error.HTTPError as e:
        return json.load(e)


def telegram(text):
    tok = env_get("TELEGRAM_BOT_TOKEN") or env_get("GITHUB_ISSUE_AGENT_TELEGRAM_BOT_TOKEN")
    chat = env_get("TELEGRAM_CHAT_ID") or env_get("GITHUB_ISSUE_AGENT_TELEGRAM_CHAT_ID")
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", data=data, timeout=10)
    except Exception as e:  # never let a notify failure hide the result
        print("telegram failed:", e, file=sys.stderr)


def stop_timer():
    subprocess.run(["systemctl", "--user", "stop", "bad4b-email-cutover.timer"], check=False)


import urllib.parse  # noqa: E402


def main():
    z = cf(f"/zones/{ZONE}")
    status = (z.get("result") or {}).get("status")
    print("zone status:", status)
    if status != "active":
        return
    routing = (cf(f"/zones/{ZONE}/email/routing").get("result") or {})
    if routing.get("enabled"):
        print("routing already enabled; stopping")
        stop_timer()
        return
    recs = cf(f"/zones/{ZONE}/dns_records?per_page=100").get("result") or []
    temp = [r for r in recs if TEMP_TAG in (r.get("comment") or "")]
    for r in temp:
        cf(f"/zones/{ZONE}/dns_records/{r['id']}", "DELETE")
    res = cf(f"/zones/{ZONE}/email/routing/dns", "POST", {})
    if not res.get("success"):
        res = cf(f"/zones/{ZONE}/email/routing/enable", "POST", {})
    routing = (cf(f"/zones/{ZONE}/email/routing").get("result") or {})
    if not routing.get("enabled"):
        for rec in TITAN:  # put Titan back: mail must always have somewhere to go
            cf(f"/zones/{ZONE}/dns_records", "POST", {**rec, "comment": f"TEMP: Titan until Cloudflare Email Routing is enabled ({TEMP_TAG})"})
        msg = f"⚠️ bad4buckingham.com is active on Cloudflare, but enabling Email Routing failed: {json.dumps(res.get('errors'))[:300]}. Mail still goes to Titan. Ask Claude to look."
        print(msg)
        telegram(msg)
        return
    msg = ("📬 bad4buckingham.com is now live on Cloudflare and its email has moved off Titan: "
           "info@ and dave@ forward to your Gmail. Send a test to dave@bad4buckingham.com from a "
           "non-Gmail account. Keep the Titan seat until it arrives.")
    print(msg)
    telegram(msg)
    stop_timer()


if __name__ == "__main__":
    main()
