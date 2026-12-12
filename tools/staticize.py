#!/usr/bin/env python3
"""staticize.py: turn a wget mirror of a WordPress/Elementor site into a clean static copy.

Usage: staticize.py <site>   (site = bad4buckingham | leorosner)

Reads ~/sites/<site>/raw, writes ~/sites/<site>/public. What it does to every page:
  * drops every <script> (WordPress, Elementor, jQuery, analytics, JSON-LD, emoji)
    and adds back only the small vanilla script in SITE_JS, if the site needs one;
  * drops generator tags, wp-json / oEmbed / RSD / shortlink / feed links, preconnects;
  * keeps every stylesheet, copied locally with its fonts and images, so the look stays;
  * points images at local copies of the originals (no Jetpack i0.wp.com CDN);
  * rewrites rac.yox.mybluehost.me (the Bluehost temp domain) to the site's own domain
    in links, canonical and og:url;
  * applies the site's own fixes (FIXES below).
Asset fetches go to the Bluehost origin (ORIGIN_IP) because the public hostname sits
behind a bot challenge that refuses this machine.
"""
import hashlib, os, re, subprocess, sys
from pathlib import Path
from urllib.parse import urlsplit, unquote
from bs4 import BeautifulSoup, Comment

SITE = sys.argv[1]
HOME = Path.home() / "sites" / SITE
RAW, OUT = HOME / "raw", HOME / "public"
UA = "Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
ORIGIN_IP = "50.6.108.42"

CONF = {
    "bad4buckingham": {
        "domain": "bad4buckingham.com",
        "pages": {  # output path -> raw file
            "index.html": "bad4buckingham.com/index.html",
            "supporting-documents-and-links/index.html": "bad4buckingham.com/supporting-documents-and-links/index.html",
            "dan-grey-township-engineer-political-donation/index.html":
                "bad4buckingham.com/dan-grey-township-engineer-political-donation/index.html",
            "privacy-policy/index.html": "rac.yox.mybluehost.me/privacy-policy.html",
            "terms/index.html": "rac.yox.mybluehost.me/terms-conditions.html",
        },
        "canonical": {
            "privacy-policy/index.html": "/privacy-policy/",
            "terms/index.html": "/terms/",
        },
    },
    "leorosner": {
        "domain": "leorosner.com",
        "pages": {"index.html": "leorosner.com/index.html"},
        "canonical": {},
    },
}[SITE]
DOMAIN = CONF["domain"]
ASSET_HOSTS = {DOMAIN, "www." + DOMAIN, "rac.yox.mybluehost.me"}

fetched: dict[str, str] = {}  # remote path -> local path (both start with /)


def glob_escape(s: str) -> str:
    return re.sub(r"([*?\[])", r"[\1]", s)


def fetch(path: str) -> bool:
    """Download https://DOMAIN<path> from the origin into OUT<path>. True if present."""
    dest = OUT / path.lstrip("/")
    if dest.exists() and dest.stat().st_size > 0:
        return True
    # prefer what wget already mirrored (it saved query-string variants under odd names)
    rawf = RAW / DOMAIN / path.lstrip("/")
    cands = [rawf]
    if rawf.parent.is_dir():
        cands += sorted(rawf.parent.glob(glob_escape(rawf.name) + "?*"))
    for cand in cands:
        if cand.is_file() and cand.stat().st_size > 0:
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(cand.read_bytes())
            return True
    dest.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["curl", "-skf", "--max-time", "60", "-A", UA,
                        "--resolve", f"{DOMAIN}:443:{ORIGIN_IP}", "-o", str(dest),
                        f"https://{DOMAIN}{path}"])
    if r.returncode != 0:
        dest.unlink(missing_ok=True)
        print(f"  ! could not fetch {path}", file=sys.stderr)
        return False
    return True


def local_path(url: str, base_path: str = "/") -> str | None:
    """Map an asset URL on the site (or its temp domain / Jetpack CDN) to a local path."""
    url = url.strip().replace("&amp;", "&").replace("&#038;", "&")
    if url.startswith("data:") or url.startswith("#") or not url:
        return None
    if url.startswith("//"):
        url = "https:" + url
    s = urlsplit(url)
    host, path = s.netloc.lower(), unquote(s.path)
    if re.fullmatch(r"i\d\.wp\.com", host):  # Jetpack Photon: /<host>/<path>
        parts = path.lstrip("/").split("/", 1)
        if len(parts) == 2 and parts[0] in ASSET_HOSTS:
            host, path = parts[0], "/" + parts[1]
        else:
            return None
    if host and host not in ASSET_HOSTS:
        return None
    if not host:
        if not path.startswith("/"):
            path = os.path.normpath(os.path.join(os.path.dirname(base_path), path))
    return path


def localize_css(css: str, css_path: str) -> str:
    def repl(m):
        raw = m.group(2)
        p = local_path(raw, css_path)
        if not p:
            return m.group(0)
        if p not in fetched:
            fetched[p] = p if fetch(p) else ""
            if fetched[p] and p.endswith(".css"):
                process_css_file(p)
        return f"url({m.group(1)}{p}{m.group(1)})" if fetched[p] else m.group(0)
    css = re.sub(r"url\(\s*(['\"]?)([^'\")]+)\1\s*\)", repl, css)

    def imp(m):  # @import "x.css"
        p = local_path(m.group(2), css_path)
        if p and fetch(p):
            process_css_file(p)
            return f'@import "{p}"'
        return m.group(0)
    return re.sub(r"@import\s+(['\"])([^'\"]+)\1", imp, css)


done_css: set[str] = set()


def process_css_file(p: str):
    if p in done_css:
        return
    done_css.add(p)
    f = OUT / p.lstrip("/")
    f.write_text(localize_css(f.read_text(errors="replace"), p))


def asset(url: str) -> str | None:
    p = local_path(url)
    if not p:
        return None
    if p not in fetched:
        fetched[p] = p if fetch(p) else ""
        if fetched[p] and p.endswith(".css"):
            process_css_file(p)
    return fetched[p] or None


def own_url(url: str) -> str:
    """Rewrite temp-domain and www links to the site's own domain."""
    url = re.sub(r"https?://rac\.yox\.mybluehost\.me", f"https://{DOMAIN}", url)
    url = re.sub(rf"https?://www\.{re.escape(DOMAIN)}", f"https://{DOMAIN}", url)
    url = re.sub(rf"^http://{re.escape(DOMAIN)}", f"https://{DOMAIN}", url)
    return url


DROP_LINK_RELS = {"alternate", "EditURI", "https://api.w.org/", "shortlink", "profile",
                  "preconnect", "dns-prefetch", "pingback", "wlwmanifest", "prefetch", "preload", "modulepreload"}


def clean(soup: BeautifulSoup, out_rel: str):
    for t in soup.find_all(["script", "noscript"]):
        t.decompose()
    for c in soup.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()
    for m in soup.find_all("meta"):
        if m.get("name", "").lower() in {"generator", "msapplication-tileimage"}:
            m.decompose()
    for l in soup.find_all("link"):
        rels = l.get("rel") or []
        if any(r in DROP_LINK_RELS for r in rels):
            l.decompose()
    for s in soup.find_all("style"):
        if s.get("id", "").startswith("wp-emoji"):
            s.decompose()
            continue
        if s.string:
            s.string = localize_css(s.string, "/" + out_rel)
    # stylesheets -> local
    for l in soup.find_all("link", rel="stylesheet"):
        p = asset(l.get("href", ""))
        if p:
            l["href"] = p
        else:
            print(f"  ! dropped stylesheet {l.get('href')}", file=sys.stderr)
            l.decompose()
    # images -> local originals
    for img in soup.find_all(["img", "source"]):
        for a in ("data-src", "data-lazy-src"):
            if img.get(a):
                img["src"] = img[a]
                del img[a]
        if img.get("src"):
            p = asset(img["src"])
            if p:
                img["src"] = p
        for a in ("srcset", "data-srcset"):
            if img.get(a):
                parts = []
                for item in img[a].split(","):
                    bits = item.strip().split()
                    if not bits:
                        continue
                    p = asset(bits[0])
                    if p and (p + " " + " ".join(bits[1:])).strip() not in parts:
                        # Jetpack resize variants all map to the same original: keep one
                        if any(x.split()[0] == p for x in parts):
                            continue
                        parts.append((p + " " + " ".join(bits[1:])).strip())
                if parts:
                    img["srcset"] = ", ".join(parts) if len(parts) > 1 else parts[0].split()[0]
                    if len(parts) == 1:
                        del img["srcset"]
                        img.attrs.pop("sizes", None)
                else:
                    del img[a]
                    img.attrs.pop("sizes", None)
        img.attrs.pop("data-recalc-dims", None)
        if img.get("sizes", "").startswith("auto"):
            img["sizes"] = img["sizes"].replace("auto, ", "")
    # inline style background images
    for el in soup.find_all(style=True):
        if "url(" in el["style"]:
            el["style"] = localize_css(el["style"], "/" + out_rel)
    # elementor hides animated elements until its JS runs
    for el in soup.select(".elementor-invisible"):
        el["class"] = [c for c in el["class"] if c != "elementor-invisible"]
    # links, canonical, og:url
    for a in soup.find_all(href=True):
        a["href"] = own_url(a["href"])
        p = local_path(a["href"])
        if p and "/wp-content/uploads/" in p and not p.endswith("/"):
            got = asset(a["href"])
            if got:
                a["href"] = got
    for m in soup.find_all("meta", content=True):
        if m.get("property") in ("og:url", "og:image", "twitter:image") or m.get("name") in ("twitter:image",):
            m["content"] = own_url(m["content"])
            if m.get("property") in ("og:image",) or m.get("name") == "twitter:image":
                p = asset(m["content"])
                if p:
                    m["content"] = f"https://{DOMAIN}{p}"
        else:
            m["content"] = own_url(m["content"])


def fix_bad4buckingham(soup: BeautifulSoup, out_rel: str):
    # Privacy / Terms live at /privacy-policy/ and /terms/ now
    for a in soup.find_all(href=True):
        h = a["href"]
        path = urlsplit(h).path if h.startswith("http") and DOMAIN in h else h
        if re.fullmatch(r"/privacy(-policy)?/?", path):
            a["href"] = "/privacy-policy/"
        elif re.fullmatch(r"/terms(-conditions|-and-conditions)?/?", path):
            a["href"] = "/terms/"
    # The WordPress contact form -> plain POST to the Pages Function. Labels, the SMS
    # consent wording and the markup classes (so it looks the same) are kept as-is.
    for form in soup.select("form.elementor-form"):
        form["action"] = "/api/contact"
        form["method"] = "post"
        for h in form.find_all("input", type="hidden"):
            h.decompose()
        rename = {"form_fields[name]": "name", "form_fields[email]": "email",
                  "form_fields[message]": "message"}
        for el in form.find_all(["input", "textarea"]):
            n = el.get("name", "")
            if n in rename:
                el["name"] = rename[n]
            elif el.get("type") == "number" or "Phone" in (el.find_previous("label") or {}).get_text(""):
                if el.get("type") == "number":
                    el["name"] = "phone"
                    el["type"] = "tel"
                    for a in ("min", "max"):
                        el.attrs.pop(a, None)
            if el.get("type") == "checkbox":
                el["name"] = "sms_consent"
                label = form.find("label", attrs={"for": el.get("id")})
                el["value"] = re.sub(r"\s+", " ", label.get_text(" ")).strip() if label else "yes"
        # honeypot: real people never see or fill it
        hp = soup.new_tag("div", style="position:absolute;left:-10000px;width:1px;height:1px;overflow:hidden", attrs={"aria-hidden": "true"})
        inp = soup.new_tag("input", attrs={"type": "text", "name": "company", "tabindex": "-1", "autocomplete": "off"})
        hp.append(inp)
        form.insert(0, hp)
    canon = CONF["canonical"].get(out_rel)
    if canon:
        for l in soup.find_all("link", rel="canonical"):
            l["href"] = f"https://{DOMAIN}{canon}"
        for m in soup.find_all("meta", property="og:url"):
            m["content"] = f"https://{DOMAIN}{canon}"


def fix_leorosner(soup: BeautifulSoup, out_rel: str):
    # The theme's placeholder links: "#" menu/footer items, and social icons pointing at
    # the bare linkedin/facebook/instagram home pages. Remove the item, not just the link,
    # and then any menu left empty (the header menu and its hamburger go entirely).
    PLACEHOLDER = {"#", "", "#0", "https://linkedin.com", "https://facebook.com",
                   "https://instagram.com", "https://twitter.com", "https://x.com"}
    for a in soup.find_all("a", href=True):
        if a["href"].strip().rstrip("/") in PLACEHOLDER or a["href"].strip() in PLACEHOLDER:
            li = a.find_parent("li")
            (li or a).decompose()
    for ul in soup.select("ul.wp-block-navigation__container, ul.wp-block-social-links"):
        if not ul.find("li"):
            nav = ul.find_parent("nav") if "wp-block-navigation__container" in ul.get("class", []) else None
            (nav or ul).decompose()
    # "WordPress Theme by SuperbThemes": no longer WordPress
    for a in soup.find_all("a", href=re.compile(r"superbthemes\.com")):
        p = a.find_parent("p")
        a.decompose()
        if p:
            for t in p.find_all(string=re.compile(r"WordPress Theme by")):
                t.replace_with(t.replace("WordPress Theme by", "").rstrip(" |·-"))
    # the WordPress home on the temp domain was /website_7896aef4/
    for el in soup.find_all(href=re.compile(r"/website_7896aef4/?$")):
        el["href"] = "https://leorosner.com/"
    for m in soup.find_all("meta", property="og:url"):
        m["content"] = "https://leorosner.com/"
    for l in soup.find_all("link", rel="canonical"):
        l["href"] = "https://leorosner.com/"
    title = "Leo Rosner | Urban Planning and Geographic Analysis, University of Pittsburgh"
    desc = ("Leo Rosner is studying for a B.A. in Urban Planning and Geographic Analysis "
            "at the University of Pittsburgh.")
    if soup.title:
        soup.title.string = title
    head = soup.head
    for m in head.find_all("meta", attrs={"name": "description"}):
        m.decompose()
    for m in head.find_all("meta", property=re.compile("^og:(title|description)$")):
        m.decompose()
    head.append(soup.new_tag("meta", attrs={"name": "description", "content": desc}))
    head.append(soup.new_tag("meta", attrs={"property": "og:title", "content": title}))
    head.append(soup.new_tag("meta", attrs={"property": "og:description", "content": desc}))


SITE_JS = {
    # Elementor's mobile menu needs its JS to open; this is the whole of it.
    "bad4buckingham": """
document.querySelectorAll('.elementor-menu-toggle').forEach(function(t){
  t.addEventListener('click',function(){
    var on=t.classList.toggle('elementor-active');t.setAttribute('aria-expanded',on);
    var d=t.parentElement.querySelector('.elementor-nav-menu--dropdown');
    if(d){d.style.maxHeight=on?'1000px':'';d.style.transform=on?'scaleY(1)':'';d.setAttribute('aria-hidden',!on);}
  });
});
(function(){var m=location.search.match(/[?&]sent=([01])/);var f=document.querySelector('form.elementor-form');
if(!m||!f)return;var n=document.createElement('div');n.setAttribute('role','status');
n.style.cssText='margin:0 0 16px;padding:12px 16px;border-radius:4px;font-weight:600;color:#fff;background:'+(m[1]=='1'?'#2e7d32':'#b71c1c');
n.textContent=m[1]=='1'?'Thank you. Your message has been sent.':'Sorry, your message could not be sent. Please email info@bad4buckingham.com.';
f.parentNode.insertBefore(n,f);})();""",
}


EXTRA_FILES = {
    "bad4buckingham": {
        # old WordPress addresses -> where those pages live now
        "_redirects": "\n".join([
            "/privacy /privacy-policy/ 301",
            "/privacy/ /privacy-policy/ 301",
            "/terms-conditions /terms/ 301",
            "/terms-conditions/ /terms/ 301",
            "/home / 301",
            "/index.php / 301",
        ]) + "\n",
        "_headers": "/*\n  X-Content-Type-Options: nosniff\n  Referrer-Policy: strict-origin-when-cross-origin\n  X-Frame-Options: SAMEORIGIN\n",
    },
    "leorosner": {
        "_headers": "/*\n  X-Content-Type-Options: nosniff\n  Referrer-Policy: strict-origin-when-cross-origin\n  X-Frame-Options: SAMEORIGIN\n",
    },
}


def main():
    if OUT.exists():
        subprocess.run(["rm", "-rf", str(OUT)], check=True)
    OUT.mkdir(parents=True)
    for out_rel, raw_rel in CONF["pages"].items():
        print(f"page {out_rel}")
        html = (RAW / raw_rel).read_text(errors="replace")
        soup = BeautifulSoup(html, "html.parser")
        clean(soup, out_rel)
        {"bad4buckingham": fix_bad4buckingham, "leorosner": fix_leorosner}[SITE](soup, out_rel)
        if SITE in SITE_JS:
            s = soup.new_tag("script")
            s.string = SITE_JS[SITE]
            soup.body.append(s)
        text = str(soup)
        text = re.sub(r"https?://rac\.yox\.mybluehost\.me", f"https://{DOMAIN}", text)
        dest = OUT / out_rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text)
    # strip ?ver= query strings from file names wget may have left
    for f in OUT.rglob("*?*"):
        f.rename(f.with_name(f.name.split("?")[0]))
    for name, text in EXTRA_FILES.get(SITE, {}).items():
        (OUT / name).write_text(text)
    split_large()
    print(f"assets: {sum(1 for v in fetched.values() if v)} fetched, {sum(1 for v in fetched.values() if not v)} missing")


SPLIT_AT = 20 * 1024 * 1024  # Cloudflare Pages refuses any file over 25 MiB


def split_large():
    """Store files over the Pages limit as byte-exact pieces under /_split/, listed in
    /_split/manifest.json; functions/_middleware.js joins them back at the original URL."""
    import json
    manifest = {}
    for f in sorted(OUT.rglob("*")):
        if not f.is_file() or f.stat().st_size <= SPLIT_AT or "_split" in f.parts:
            continue
        rel = "/" + str(f.relative_to(OUT))
        data = f.read_bytes()
        d = OUT / "_split"
        d.mkdir(exist_ok=True)
        parts = []
        for i in range(0, len(data), SPLIT_AT):
            name = f"{f.name}.part-{i // SPLIT_AT:02d}"
            (d / name).write_bytes(data[i:i + SPLIT_AT])
            parts.append("/_split/" + name)
        manifest[rel] = {"parts": parts, "size": len(data),
                         "sha256": hashlib.sha256(data).hexdigest()}
        f.unlink()
        print(f"  split {rel} ({len(data)} bytes) into {len(parts)} pieces")
    if manifest:
        (OUT / "_split" / "manifest.json").write_text(json.dumps(manifest, indent=1))


if __name__ == "__main__":
    main()
