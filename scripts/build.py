#!/usr/bin/env python3
"""Create a clean, allow-listed production bundle for Netlify."""

from pathlib import Path
from html import escape
import base64
import datetime
import hashlib
import os
import re
import shutil
import subprocess

INLINE_SCRIPT_RE = re.compile(
    r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", re.DOTALL | re.IGNORECASE
)


ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"

FILES = (
    "index.html",
    "404.html",
    "privacy/index.html",
    "ar/index.html",
    "ar/404.html",
    "ar/privacy/index.html",
    "ar/site.webmanifest",
    "robots.txt",
    "sitemap.xml",
    "llms.txt",
    # IndexNow key file: Bing, Yandex and others fetch it to verify URL submissions.
    "3620f4bd7ad453e5d606f1ae788e0f0d.txt",
    "site.webmanifest",
    "google89f5d47728259c41.html",
    ".well-known/security.txt",
    "css/main.css",
    "css/no-script.css",
    "css/tokens.css",
    "js/main.js",
    "js/analytics.js",
    "fonts/NotoSansArabic-Regular.woff2",
    "fonts/NotoSansArabic-OFL.txt",
    "images/hesham-orabi-portrait.avif",
    "images/hesham-orabi-portrait.webp",
    "images/hesham-orabi-portrait-mobile.avif",
    "images/hesham-orabi-portrait-mobile.webp",
    "images/avatar.webp",
    "images/logo-128.webp",
    "images/logo-256.webp",
    "images/hesham-orabi-social-preview.jpg",
    "images/hesham-orabi-social-preview-ar.jpg",
    "images/favicon.ico",
    "images/favicon-48x48.png",
    "images/favicon-32x32.png",
    "images/apple-touch-icon.png",
    "images/icon-192.png",
    "images/icon-512.png",
    "images/icon-maskable-512.png",
)


def normalize_search_console_token(raw: str) -> str:
    """Accept common Netlify paste mistakes; return '' if unusable."""
    value = raw.strip().strip("\"'")
    if not value:
        return ""

    # Full meta tag pasted by mistake
    meta = re.search(
        r'content\s*=\s*["\']([A-Za-z0-9_-]+)["\']',
        value,
        re.IGNORECASE,
    )
    if meta:
        return meta.group(1)

    # HTML-file verification name pasted into the meta-token env var
    file_match = re.fullmatch(
        r"(google[A-Za-z0-9_-]+)\.html?",
        value,
        re.IGNORECASE,
    )
    if file_match:
        # Meta tokens and HTML filenames are different GSC methods.
        # Keep the HTML file in the bundle; do not invent a meta token.
        return ""

    if re.fullmatch(r"[A-Za-z0-9_-]+", value):
        return value

    return ""


# Each sitemap URL takes its <lastmod> from the page that renders it.
SITEMAP_SOURCES = {
    "https://heshamorabi.com/": "index.html",
    "https://heshamorabi.com/ar/": "ar/index.html",
    "https://heshamorabi.com/privacy/": "privacy/index.html",
    "https://heshamorabi.com/ar/privacy/": "ar/privacy/index.html",
}

SITEMAP_URL_RE = re.compile(
    r"(<loc>(?P<loc>[^<]+)</loc>.*?<lastmod>)(?P<date>[^<]*)(</lastmod>)", re.DOTALL
)


def source_last_modified(relative: str) -> str:
    """Date the page last changed: today if it has uncommitted edits, else its
    last commit date. Returns '' when git is unavailable (e.g. no history)."""
    try:
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--", relative],
            cwd=ROOT, capture_output=True, text=True, check=True,
        ).stdout.strip()
        if dirty:
            return datetime.date.today().isoformat()
        return subprocess.run(
            ["git", "log", "-1", "--format=%cs", "--", relative],
            cwd=ROOT, capture_output=True, text=True, check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def stamp_sitemap(content: str) -> str:
    """Keep <lastmod> honest; fall back to the committed value without git."""

    def replace(match: re.Match) -> str:
        source = SITEMAP_SOURCES.get(match.group("loc"))
        date = source_last_modified(source) if source else ""
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            date = match.group("date")
        return f"{match.group(1)}{date}{match.group(4)}"

    return SITEMAP_URL_RE.sub(replace, content)


def stamp_footer_year(content: str) -> str:
    """Render the year into the HTML so it shows without JavaScript too."""
    year = str(datetime.date.today().year)
    return content.replace("<span data-year></span>", f"<span data-year>{year}</span>")


def verify_csp_script_hashes() -> int:
    """Fail the build when an inline script is not allow-listed in the CSP.

    The policy pins inline JSON-LD by hash, so editing that markup silently
    breaks the page under CSP unless netlify.toml is updated alongside it.
    """
    policy = (ROOT / "netlify.toml").read_text(encoding="utf-8")
    missing = []
    checked = 0

    for relative in FILES:
        if not relative.endswith(".html"):
            continue
        html = (ROOT / relative).read_text(encoding="utf-8")
        for match in INLINE_SCRIPT_RE.finditer(html):
            checked += 1
            digest = hashlib.sha256(match.group(1).encode("utf-8")).digest()
            token = f"sha256-{base64.b64encode(digest).decode()}"
            if token not in policy:
                missing.append(f"{relative}: {token}")

    if missing:
        raise SystemExit(
            "Inline scripts missing from the Content-Security-Policy:\n  "
            + "\n  ".join(missing)
        )

    return checked


def main() -> None:
    missing = [relative for relative in FILES if not (ROOT / relative).is_file()]
    if missing:
        raise SystemExit(f"Missing production files: {', '.join(missing)}")

    inline_scripts = verify_csp_script_hashes()

    if DIST.exists():
        shutil.rmtree(DIST)

    ga4_id = os.getenv("GA4_MEASUREMENT_ID", "").strip()
    raw_search_console = os.getenv("GOOGLE_SITE_VERIFICATION", "").strip()
    search_console_token = normalize_search_console_token(raw_search_console)

    if ga4_id and not re.fullmatch(r"G-[A-Z0-9]+", ga4_id, re.IGNORECASE):
        raise SystemExit("GA4_MEASUREMENT_ID must use the G-XXXXXXXXXX format")

    if raw_search_console and not search_console_token:
        print(
            "Warning: GOOGLE_SITE_VERIFICATION ignored "
            "(use the meta content token only, or remove the env var — "
            "HTML file verification is already shipped)."
        )

    for relative in FILES:
        source = ROOT / relative
        destination = DIST / relative
        destination.parent.mkdir(parents=True, exist_ok=True)

        if relative == "js/analytics.js":
            content = source.read_text(encoding="utf-8")
            if ga4_id:
                content = re.sub(
                    r'(?:const|var) GA4_MEASUREMENT_ID = "[^"]*";',
                    f'var GA4_MEASUREMENT_ID = "{ga4_id}";',
                    content,
                    count=1,
                )
            destination.write_text(content, encoding="utf-8")
        elif relative in {"index.html", "ar/index.html"}:
            content = source.read_text(encoding="utf-8")
            if search_console_token:
                content = content.replace(
                    "<!-- GOOGLE_SITE_VERIFICATION -->",
                    f'<meta name="google-site-verification" '
                    f'content="{escape(search_console_token, quote=True)}">',
                )
            else:
                # Remove the whole placeholder line, indentation included,
                # so no whitespace-only line is left behind.
                content = re.sub(
                    r"^[ \t]*<!-- GOOGLE_SITE_VERIFICATION -->\r?\n",
                    "",
                    content,
                    flags=re.MULTILINE,
                )
            destination.write_text(stamp_footer_year(content), encoding="utf-8")
        elif relative.endswith(".html"):
            content = source.read_text(encoding="utf-8")
            destination.write_text(stamp_footer_year(content), encoding="utf-8")
        elif relative == "sitemap.xml":
            content = source.read_text(encoding="utf-8")
            destination.write_text(stamp_sitemap(content), encoding="utf-8")
        else:
            shutil.copy2(source, destination)

    deploy_context = os.getenv("CONTEXT", "production").strip()
    if deploy_context in {"deploy-preview", "branch-deploy"}:
        (DIST / "_headers").write_text(
            "/*\n  X-Robots-Tag: noindex, nofollow, noarchive\n",
            encoding="utf-8",
        )

    effective_ga4 = ga4_id
    if not effective_ga4:
        match = re.search(
            r'(?:const|var) GA4_MEASUREMENT_ID = "(G-[A-Z0-9]+)";',
            (ROOT / "js" / "analytics.js").read_text(encoding="utf-8"),
            re.IGNORECASE,
        )
        effective_ga4 = match.group(1) if match else ""

    analytics_status = f"enabled ({effective_ga4})" if effective_ga4 else "disabled"
    if search_console_token:
        search_status = "meta tag included"
    elif (ROOT / "google89f5d47728259c41.html").is_file():
        search_status = "HTML verification file included"
    else:
        search_status = "not configured"
    print(f"Built {len(FILES)} production files in {DIST}")
    print(f"CSP: {inline_scripts} inline scripts verified against netlify.toml")
    print(f"GA4: {analytics_status}; Search Console verification: {search_status}")
    if deploy_context in {"deploy-preview", "branch-deploy"}:
        print(f"Indexing: disabled for {deploy_context}")


if __name__ == "__main__":
    main()
