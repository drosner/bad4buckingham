# bad4buckingham.com (Cloudflare Pages)

Static copy of the former Bluehost WordPress/Elementor site, served by the Cloudflare
Pages project **bad4buckingham** (bad4buckingham.com + www).

- `public/`: the site. Built by `tools/staticize.py bad4buckingham` from a wget mirror in
  `raw/` (not committed): WordPress/Elementor scripts, generator tags and wp-json/oEmbed
  links stripped, styles, fonts and images kept locally, temp-domain links rewritten.
  The Privacy Policy is at `/privacy-policy/` and the Terms at `/terms/` (old addresses
  redirect, see `public/_redirects`). The SMS consent wording is unchanged.
- The records PDF is over Pages' 25 MiB file limit, so it is stored as byte-exact pieces
  in `public/_split/`; `functions/_middleware.js` joins them back at the original URL.
  It also redirects www to the apex.
- `functions/api/contact.js`: the contact form. It validates the submission and passes
  it to the `bad4buckingham-mailer` Worker (`mailer/`) over a service binding, because
  Pages Functions cannot hold a `send_email` binding. The mailer sends it through Email
  Routing to the address in its `FORWARD_TO` secret.

Deploy:
```
cd mailer && npx wrangler deploy        # once, and after mailer changes
npx wrangler pages deploy               # from this folder
```
