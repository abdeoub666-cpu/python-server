"""SEO helpers: absolute URLs, JSON-LD, robots.txt, sitemap.xml and noindex headers."""
import json
from xml.sax.saxutils import escape

from django.conf import settings
from django.http import HttpResponse
from django.templatetags.static import static
from django.urls import reverse

from .models import Product, Store

NOINDEX_PREFIXES = ("/dashboard/", "/admin/", "/login/", "/logout/", "/password-reset/")
SITE_NAME = "Vance"


def site_url(request):
    return (settings.SITE_URL or f"{request.scheme}://{request.get_host()}").rstrip("/")


def abs_url(request, path):
    return site_url(request) + path


def ld(*objects):
    """JSON-LD as a safe string for <script type="application/ld+json"> (no raw '<' inside)."""
    data = [dict({"@context": "https://schema.org"}, **o) for o in objects]
    out = json.dumps(data if len(data) > 1 else data[0], ensure_ascii=False)
    return out.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def clip(text, n=155):
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def seo_context(request):
    base = site_url(request)
    return {
        "SITE_URL": base,
        "canonical": base + request.path,
        "og_default": base + static("og-default.png"),
        "google_verification": settings.GOOGLE_SITE_VERIFICATION,
        "instagram_url": settings.INSTAGRAM_URL,
        "email_enabled": settings.EMAIL_ENABLED,
    }


class SeoHeadersMiddleware:
    """Private pages (dashboard, admin, login, order confirmation) must never be indexed."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        p = request.path
        if p.startswith(NOINDEX_PREFIXES) or (p.startswith("/s/") and p.rstrip("/").endswith(("/thanks", "/coupon"))):
            response["X-Robots-Tag"] = "noindex, nofollow"
        return response


def robots_txt(request):
    lines = [
        "User-agent: *",
        "Allow: /",
        "Disallow: /dashboard/",
        "Disallow: /admin/",
        "Disallow: /login/",
        "Disallow: /logout/",
        "Disallow: /s/*/thanks/",
        "Disallow: /s/*/coupon/",
        "",
        f"Sitemap: {abs_url(request, '/sitemap.xml')}",
        "",
    ]
    return HttpResponse("\n".join(lines), content_type="text/plain; charset=utf-8")


def sitemap_xml(request):
    base = site_url(request)
    urls = [(base + reverse("home"), None, "1.0"), (base + reverse("signup"), None, "0.5"),
            (base + reverse("terms"), None, "0.3"), (base + reverse("privacy"), None, "0.3")]
    products = Product.objects.filter(active=True).select_related("store").order_by("store_id", "-id")
    seen = set()
    for p in products[:45000]:
        if p.store_id not in seen:
            seen.add(p.store_id)
            urls.append((base + reverse("storefront", args=[p.store.slug]), None, "0.7"))
        urls.append((base + reverse("storefront_product", args=[p.store.slug, p.pk]),
                     p.created_at.date().isoformat(), "0.6"))
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for loc, last, prio in urls:
        out.append(f"<url><loc>{escape(loc)}</loc>" + (f"<lastmod>{last}</lastmod>" if last else "")
                   + f"<priority>{prio}</priority></url>")
    out.append("</urlset>")
    return HttpResponse("\n".join(out), content_type="application/xml; charset=utf-8")


def google_verification_file(request):
    """Google Search Console ownership file (HTML file method). Must stay online after verification."""
    return HttpResponse("google-site-verification: googleec2bfa3f0f2179d7.html", content_type="text/html; charset=utf-8")
