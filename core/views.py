import csv
from datetime import timedelta
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Prefetch, Q, Sum
from django.core.cache import cache
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views.decorators.http import require_POST

from .seo import abs_url, clip, ld
from .forms import BlockedPhoneForm, CategoryForm, CouponForm, OrderForm, ProductForm, SignupForm, StoreSettingsForm
from .models import PLANS, StoreMedia, PRESET_COLORS, WILAYA_CHOICES, BlockedPhone, Category, Coupon, DeliveryRate, Order, Product, ProductImage, Store

User = get_user_model()


def store_view(view):
    """Only a logged-in merchant with a store may enter. The store always comes from the login,
    never from the address, so one merchant can never reach another merchant's data."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        store = getattr(request.user, "store", None)
        if store is None:
            return redirect("admin:index") if request.user.is_staff else redirect("signup")
        request.store = store
        return view(request, *args, **kwargs)

    return login_required(wrapper)


# ---------------------------------------------------------------- public site
FAQ = [
    ("هل أحتاج إلى خبرة في البرمجة؟", "لا. تنشئ حسابك وتضيف منتجاتك بالصور والمقاسات، ويصبح متجرك جاهزاً برابط تشاركه مع زبائنك."),
    ("كيف يدفع الزبون؟", "الدفع عند الاستلام، وتؤكد الطلب بالهاتف قبل الشحن."),
    ("كيف أدفع اشتراك الباقة؟", "الدفع بالتواصل معنا في إنستغرام مع فريق Vance، وبعد الدفع نفعّل باقتك خلال وقت قصير."),
    ("هل توجد باقة مجانية؟", "نعم، الباقة المجانية تسمح بـ 5 منتجات وصورة واحدة لكل منتج، وتجرّبها قبل أن تدفع."),
    ("هل أستطيع تغيير لون متجري؟", "نعم، من إعدادات المتجر. عدد الألوان المتاحة يزيد مع الباقة."),
]


def home(request):
    base = abs_url(request, "")
    seo = {
        "title": "Vance | أنشئ متجرك الإلكتروني في الجزائر بسهولة",
        "description": "Vance منصة جزائرية لإنشاء متجر إلكتروني: أضف منتجاتك بالصور والألوان والمقاسات، استقبل الطلبات بالدفع عند الاستلام وتابع مبيعاتك. ابدأ مجاناً.",
        "ld": ld(
            {"@type": "Organization", "name": "Vance", "url": base + "/", "logo": abs_url(request, static("icon-512.png"))},
            {"@type": "WebSite", "name": "Vance", "url": base + "/", "inLanguage": "ar"},
            {"@type": "SoftwareApplication", "name": "Vance", "applicationCategory": "BusinessApplication",
             "operatingSystem": "Web", "inLanguage": "ar", "url": base + "/",
             "description": "منصة لإنشاء متجر إلكتروني وإدارة الطلبات للتاجر الجزائري.",
             "offers": [{"@type": "Offer", "name": f"الباقة {p['name']}", "price": str(p["dzd"]), "priceCurrency": "DZD"}
                        for p in PLANS.values()]},
            {"@type": "FAQPage", "mainEntity": [
                {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in FAQ]},
        ),
    }
    return render(request, "landing.html", {"plans": PLANS, "faq": FAQ, "seo": seo})


def signup(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        with transaction.atomic():
            user = User.objects.create_user(username=d["email"], email=d["email"], password=d["password1"])
            Store.objects.create(owner=user, name=d["store_name"], slug=d["store_slug"])
        login(request, user)
        messages.success(request, "تم إنشاء متجرك! اختر لونه وأضف أول منتج.")
        return redirect("store_settings")
    return render(request, "auth_signup.html", {"form": form})


# ---------------------------------------------------------------- dashboard
@store_view
def dashboard(request):
    store = request.store
    orders = store.orders.all()
    now = timezone.localtime()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = today_start.replace(day=1)
    level = store.rules["stats"]
    ctx = {
        "store": store,
        "level": level,
        "total": orders.count(),
        "today": orders.filter(created_at__gte=today_start).count(),
        "recent": orders[:6],
    }
    ctx["low_stock"] = list(store.products.filter(stock__isnull=False, stock__lte=5).order_by("stock")[:8])
    if level >= 2:
        ctx["month"] = orders.filter(created_at__gte=month_start).count()
        days = [today_start - timedelta(days=i) for i in range(6, -1, -1)]
        counts = {d.date(): 0 for d in days}
        for created in orders.filter(created_at__gte=days[0]).values_list("created_at", flat=True):
            k = timezone.localtime(created).date()
            if k in counts:
                counts[k] += 1
        top = max(counts.values()) or 1
        ctx["week"] = [{"label": d.strftime("%d/%m"), "n": counts[d.date()], "h": max(4, round(counts[d.date()] * 100 / top)) if counts[d.date()] else 4} for d in days]
        delivered = orders.filter(status=Order.DELIVERED)
        n_deliv = delivered.count()
        revenue = sum(o.total for o in delivered)
        ctx["avg_order"] = round(revenue / n_deliv) if n_deliv else 0
        ctx["month_revenue"] = sum(o.total for o in delivered.filter(created_at__gte=month_start))
        total_n = ctx["total"]
        ctx["rate_delivered"] = round(n_deliv * 100 / total_n) if total_n else 0
        bad = orders.filter(status__in=[Order.CANCELLED, Order.RETURNED]).count()
        ctx["rate_bad"] = round(bad * 100 / total_n) if total_n else 0
        by_status = dict(orders.values_list("status").annotate(n=Count("id")))
        ctx["statuses"] = [(label, by_status.get(code, 0)) for code, label in Order.STATUS_CHOICES]
        ctx["revenue"] = sum(o.total for o in orders.filter(status=Order.DELIVERED))
    if level >= 3:
        ctx["top_products"] = list(orders.values("product_name").annotate(n=Sum("quantity")).order_by("-n")[:5])
        ctx["top_wilayas"] = list(orders.values("wilaya").annotate(n=Count("id")).order_by("-n")[:5])
    return render(request, "dash_dashboard.html", ctx)


@store_view
def orders(request):
    store = request.store
    qs = store.orders.all()
    status = request.GET.get("status", "")
    if status in dict(Order.STATUS_CHOICES):
        qs = qs.filter(status=status)
    page = Paginator(qs, 25).get_page(request.GET.get("page"))
    return render(request, "dash_orders.html", {
        "store": store, "page": page, "status": status, "statuses": Order.STATUS_CHOICES,
    })


@store_view
@require_POST
def order_status(request, pk):
    order = get_object_or_404(Order, pk=pk, store=request.store)
    new = request.POST.get("status")
    if new in dict(Order.STATUS_CHOICES) and new != order.status:
        gone = (Order.CANCELLED, Order.RETURNED)
        with transaction.atomic():
            if order.product_id and ((new in gone) != (order.status in gone)):
                p = Product.objects.select_for_update().get(pk=order.product_id)
                if p.stock is not None:
                    # cancelled / returned: the pieces go back on the shelf; reopened: take them again
                    p.stock = p.stock + order.quantity if new in gone else max(0, p.stock - order.quantity)
                    p.save(update_fields=["stock"])
            order.status = new
            order.save(update_fields=["status"])
    return redirect(request.POST.get("next") if (request.POST.get("next") or "").startswith("/dashboard/") else "orders")


def _csv_safe(value):
    """Stops spreadsheet programs from running text that begins with = + - @ as a formula."""
    value = str(value)
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


@store_view
def orders_export(request):
    store = request.store
    if not store.rules["export"]:
        messages.error(request, "تصدير الطلبات متاح في الباقتين الأسبوعية والشهرية.")
        return redirect("plan")
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="orders-{store.slug}.csv"'
    response.write("﻿")  # lets Excel read Arabic correctly
    writer = csv.writer(response)
    writer.writerow(["التاريخ", "الاسم", "الهاتف", "الولاية", "البلدية", "العنوان", "المنتج", "المقاس", "اللون", "الكمية", "نوع التوصيل", "سعر التوصيل", "كود التخفيض", "قيمة التخفيض", "الإجمالي", "الحالة"])
    for o in store.orders.all():
        writer.writerow([
            timezone.localtime(o.created_at).strftime("%Y-%m-%d %H:%M"), _csv_safe(o.customer_name), o.phone,
            o.wilaya, _csv_safe(o.commune), _csv_safe(o.address), _csv_safe(o.product_name), _csv_safe(o.size), _csv_safe(o.color), o.quantity, o.delivery_label, o.delivery_price, o.coupon_code, o.discount, o.total,
            o.get_status_display(),
        ])
    return response


def _light_images():
    """Loads only image ids (not the heavy picture bytes) for lists."""
    return Prefetch("images", queryset=ProductImage.objects.only("id", "product_id", "order"))


@store_view
def products(request):
    store = request.store
    return render(request, "dash_products.html", {
        "store": store, "items": store.products.prefetch_related(_light_images()), "limit": store.product_limit(),
        "can_add": store.can_add_product(),
    })


@store_view
def product_new(request):
    store = request.store
    if not store.can_add_product():
        messages.error(request, "وصلت إلى الحد الأقصى للمنتجات في باقتك. رقِّ باقتك لإضافة المزيد.")
        return redirect("plan")
    form = ProductForm(request.POST or None, request.FILES or None, store=store)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            product = form.save(commit=False)
            product.store = store
            product.save()
            form.save_images(product)
            form.save_offers(product)
        messages.success(request, "تمت إضافة المنتج.")
        return redirect("products")
    return render(request, "dash_product_form.html", {"store": store, "form": form, "title": "منتج جديد",
                                                     "image_limit": store.image_limit()})


@store_view
def product_edit(request, pk):
    product = get_object_or_404(Product, pk=pk, store=request.store)
    form = ProductForm(request.POST or None, request.FILES or None, instance=product, store=request.store)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            form.save()
        messages.success(request, "تم حفظ التعديلات.")
        return redirect("products")
    return render(request, "dash_product_form.html", {"store": request.store, "form": form, "title": "تعديل المنتج",
                                                     "image_limit": request.store.image_limit()})


@store_view
@require_POST
def product_delete(request, pk):
    get_object_or_404(Product, pk=pk, store=request.store).delete()
    messages.success(request, "تم حذف المنتج.")
    return redirect("products")


def _price_or_none(raw):
    raw = (raw or "").strip()
    if not raw:
        return None
    if not raw.isdigit() or len(raw) > 6:
        raise ValueError
    return int(raw)


@store_view
def delivery(request):
    store = request.store
    if request.method == "POST":
        try:
            home = _price_or_none(request.POST.get("delivery_home")) or 0
            office = _price_or_none(request.POST.get("delivery_office")) or 0
            free_over = _price_or_none(request.POST.get("free_delivery_over"))
            rows = {}
            for key, _ in WILAYA_CHOICES:
                code = key[:2]
                rows[key] = (_price_or_none(request.POST.get(f"home_{code}")),
                             _price_or_none(request.POST.get(f"office_{code}")))
        except ValueError:
            messages.error(request, "اكتب الأسعار أرقاماً صحيحة فقط (بدون فواصل أو رموز).")
        else:
            with transaction.atomic():
                store.delivery_home, store.delivery_office, store.free_delivery_over = home, office, free_over
                store.save(update_fields=["delivery_home", "delivery_office", "free_delivery_over"])
                for key, (h, o) in rows.items():
                    if h is None and o is None:
                        DeliveryRate.objects.filter(store=store, wilaya=key).delete()
                    else:
                        DeliveryRate.objects.update_or_create(
                            store=store, wilaya=key, defaults={"home_price": h, "office_price": o})
            messages.success(request, "تم حفظ أسعار التوصيل.")
            return redirect("delivery")
    rates = {r.wilaya: r for r in store.delivery_rates.all()}
    rows = [{"code": k[:2], "name": k, "rate": rates.get(k)} for k, _ in WILAYA_CHOICES]
    return render(request, "dash_delivery.html", {"store": store, "rows": rows})


@store_view
def store_settings(request):
    store = request.store
    form = StoreSettingsForm(request.POST or None, request.FILES or None, instance=store)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "تم حفظ إعدادات المتجر.")
        return redirect("store_settings")
    allowed = {c[0] for c in store.allowed_colors()}
    swatches = [{"hex": h, "name": n, "locked": h not in allowed} for h, n in PRESET_COLORS]
    return render(request, "dash_settings.html", {
        "store": store, "form": form, "swatches": swatches, "current": store.display_color,
    })


@store_view
def plan_page(request):
    store = request.store
    return render(request, "dash_plan.html", {
        "store": store, "plans": PLANS, "contact": settings.CONTACT_INFO,
        "products_count": store.products.count(),
    })


@store_view
def categories(request):
    store = request.store
    form = CategoryForm(request.POST or None, store=store)
    if request.method == "POST" and form.is_valid():
        Category.objects.create(store=store, name=form.cleaned_data["name"])
        messages.success(request, "تمت إضافة الفئة.")
        return redirect("categories")
    items = store.categories.annotate(n=Count("products"))
    return render(request, "dash_categories.html", {"store": store, "form": form, "items": items})


@store_view
@require_POST
def category_delete(request, pk):
    get_object_or_404(Category, pk=pk, store=request.store).delete()
    messages.success(request, "تم حذف الفئة. منتجاتها بقيت بدون فئة.")
    return redirect("categories")


@store_view
def blocked(request):
    store = request.store
    if not store.rules["blacklist"]:
        messages.error(request, "القائمة السوداء متاحة في الباقة الشهرية.")
        return redirect("plan")
    form = BlockedPhoneForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        BlockedPhone.objects.get_or_create(store=store, phone=form.cleaned_data["phone"])
        messages.success(request, "تمت إضافة الرقم إلى القائمة السوداء.")
        return redirect("blocked")
    return render(request, "dash_blocked.html", {"store": store, "form": form, "items": store.blocked_phones.all()})


@store_view
def coupons(request):
    store = request.store
    form = CouponForm(request.POST or None, store=store)
    if request.method == "POST" and form.is_valid():
        if store.coupons.count() >= 50:
            messages.error(request, "وصلت إلى الحد الأقصى (50 كوداً).")
        else:
            c = form.save(commit=False)
            c.store = store
            c.save()
            messages.success(request, "تم إنشاء الكود.")
            return redirect("coupons")
    return render(request, "dash_coupons.html", {"store": store, "form": form, "items": store.coupons.all()})


@store_view
@require_POST
def coupon_toggle(request, pk):
    c = get_object_or_404(Coupon, pk=pk, store=request.store)
    c.active = not c.active
    c.save(update_fields=["active"])
    return redirect("coupons")


@store_view
@require_POST
def coupon_delete(request, pk):
    get_object_or_404(Coupon, pk=pk, store=request.store).delete()
    return redirect("coupons")


@store_view
@require_POST
def blocked_delete(request, pk):
    get_object_or_404(BlockedPhone, pk=pk, store=request.store).delete()
    return redirect("blocked")


# ---------------------------------------------------------------- public store
def _store_or_404(slug):
    return get_object_or_404(Store, slug=slug)


def storefront(request, slug):
    store = _store_or_404(slug)
    cats = list(store.categories.filter(products__active=True).distinct())
    current = None
    items = store.products.filter(active=True)
    cid = request.GET.get("c", "")
    if cid.isdigit():
        current = next((c for c in cats if c.pk == int(cid)), None)
        if current:
            items = items.filter(category=current)
    items = items.prefetch_related(_light_images())
    if store.show_buyers:
        items = items.annotate(buyers_n=Count("orders", filter=~Q(orders__status__in=[Order.CANCELLED, Order.RETURNED])))
    listing = list(items)
    url = abs_url(request, reverse("storefront", args=[store.slug]))
    image = (abs_url(request, reverse("store_cover", args=[store.slug])) if store.has_cover
             else abs_url(request, reverse("store_logo", args=[store.slug])) if store.has_logo else "")
    seo = {
        "title": f"{store.name} | متجر إلكتروني في الجزائر",
        "description": f"تسوّق من {store.name}: {'، '.join(p.name for p in listing[:3])}. اطلب أونلاين والدفع عند الاستلام." if listing
                       else f"متجر {store.name} على Vance.",
        "robots": None if listing else "noindex,follow",
        "image": image,
        "ld": ld({"@type": "OnlineStore", "name": store.name, "url": url, **({"logo": abs_url(request, reverse("store_logo", args=[store.slug]))} if store.has_logo else {}),
                  **({"telephone": "+213" + store.phone[1:]} if store.phone else {}), "inLanguage": "ar", "areaServed": "DZ"}),
    }
    return render(request, "shop_store.html", {
        "store": store, "items": listing, "cats": cats, "current": current, "seo": seo})


def coupon_check(request, slug):
    """Live preview for the order form. The real discount is always recomputed when the order is saved."""
    store = _store_or_404(slug)
    key = f"cpn:{request.META.get('REMOTE_ADDR', '')}"
    n = cache.get(key, 0)
    if n >= 30:
        return JsonResponse({"ok": False, "msg": "محاولات كثيرة. حاول بعد قليل."}, status=429)
    cache.set(key, n + 1, 600)
    code = (request.GET.get("code") or "").strip().upper()[:20]
    pid = request.GET.get("p", "")
    product = Product.objects.filter(pk=pid, store=store, active=True).first() if pid.isdigit() else None
    qty = request.GET.get("q", "1")
    qty = int(qty) if qty.isdigit() and 1 <= int(qty) <= 20 else 1
    c = Coupon.objects.filter(store=store, code=code).first() if code else None
    if not product or not c or not c.available:
        return JsonResponse({"ok": False, "msg": "الكود غير صالح."})
    return JsonResponse({"ok": True, "discount": c.discount_for(product.unit_price_for(qty) * qty), "msg": f"تم تطبيق تخفيض {c.label}"})


def _product_seo(request, store, product):
    first = next(iter(product.images.all()), None)
    img = abs_url(request, reverse("product_image", args=[first.pk])) if first else ""
    url = abs_url(request, reverse("storefront_product", args=[store.slug, product.pk]))
    offer = {"@type": "Offer", "url": url, "priceCurrency": "DZD", "price": str(product.price),
             "availability": "https://schema.org/OutOfStock" if product.sold_out else "https://schema.org/InStock",
             "seller": {"@type": "Organization", "name": store.name}}
    prod = {"@type": "Product", "name": product.name, "url": url, "offers": offer}
    if product.description:
        prod["description"] = clip(product.description, 300)
    if img:
        prod["image"] = [img]
    crumbs = {"@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": store.name, "item": abs_url(request, reverse("storefront", args=[store.slug]))},
        {"@type": "ListItem", "position": 2, "name": product.name, "item": url}]}
    return {
        "title": f"{product.name} | {store.name}",
        "description": clip(product.description) or f"اطلب {product.name} من {store.name} بسعر {product.price} دج. الدفع عند الاستلام.",
        "image": img, "og_type": "product", "ld": ld(prod, crumbs),
    }


def _offer_cards(product):
    """Selectable offer cards (like 'buy 1' / 'buy 2'): only when the merchant set quantity offers or free delivery by quantity."""
    qtys = {o.min_qty for o in product.quantity_offers.all()}
    if product.free_delivery_qty:
        qtys.add(product.free_delivery_qty)
    if not qtys:
        return []
    cards = []
    for q in [1] + sorted(qtys):
        unit = product.unit_price_for(q)
        cards.append({"qty": q, "total": unit * q, "old": product.price * q if unit < product.price else None,
                      "free_delivery": product.free_delivery_for(q), "unit": unit,
                      "title": "اشترِ قطعة واحدة" if q == 1 else "اشترِ قطعتين" if q == 2 else f"اشترِ {q} قطع"})
    best = min(cards[1:], key=lambda c: c["unit"]) if len(cards) > 1 else None
    if best and best["unit"] < product.price:
        best["best"] = True
    return cards


def _product_ctx(store, product, form, request=None):
    return {
        "offer_cards": _offer_cards(product),
        "store": store, "product": product, "form": form, "seo": _product_seo(request, store, product) if request else {},
        "delivery_json": {
            "rates": {k: list(v) for k, v in store.delivery_table().items()},
            "free_over": store.free_delivery_over, "price": product.price, "free_qty": product.free_delivery_qty,
            "tiers": [[o.min_qty, o.unit_price] for o in product.quantity_offers.all()],
            "pid": product.pk, "coupon_url": reverse("coupon_check", args=[store.slug]),
        },
    }


def _media_response(store, field):
    media = StoreMedia.objects.filter(store=store).values_list(field, flat=True).first()
    if not media:
        raise Http404
    response = HttpResponse(bytes(media), content_type="image/jpeg")
    response["Cache-Control"] = "public, max-age=86400"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def store_logo(request, slug):
    return _media_response(_store_or_404(slug), "logo")


def store_cover(request, slug):
    return _media_response(_store_or_404(slug), "cover")


def storefront_product(request, slug, pk):
    store = _store_or_404(slug)
    product = get_object_or_404(Product.objects.prefetch_related(_light_images()), pk=pk, store=store, active=True)
    form = OrderForm(request.POST or None, sizes=product.size_list, colors=[c["name"] for c in product.color_list])
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        recent = Order.objects.filter(store=store, phone=d["phone"],
                                      created_at__gte=timezone.now() - timedelta(hours=1)).count()
        if store.rules["blacklist"] and BlockedPhone.objects.filter(store=store, phone=d["phone"]).exists():
            form.add_error("phone", "لا يمكن قبول طلب من هذا الرقم.")
        elif recent >= 3:
            form.add_error("phone", "أرسلت عدة طلبات مؤخراً. حاول لاحقاً أو انتظر اتصال المتجر.")
        elif d.get("coupon") and not Coupon.objects.filter(store=store, code=d["coupon"].strip().upper(), active=True).exists():
            form.add_error("coupon", "كود التخفيض غير صالح.")
        elif product.stock is not None and d["quantity"] > product.stock:
            form.add_error("quantity", "نفد المخزون." if product.stock <= 0 else f"المتوفر فقط {product.stock} قطعة.")
        else:
            with transaction.atomic():
                locked = Product.objects.select_for_update().get(pk=product.pk)
                if locked.stock is not None:
                    if d["quantity"] > locked.stock:
                        form.add_error("quantity", "نفد المخزون." if locked.stock <= 0 else f"المتوفر فقط {locked.stock} قطعة.")
                        return render(request, "shop_product.html", _product_ctx(store, product, form, request))
                    locked.stock -= d["quantity"]
                    locked.save(update_fields=["stock"])
                unit = product.unit_price_for(d["quantity"])
                discount, code = 0, ""
                if d.get("coupon"):
                    c = Coupon.objects.select_for_update().get(store=store, code=d["coupon"].strip().upper())
                    if not c.available:
                        form.add_error("coupon", "كود التخفيض غير صالح.")
                        return render(request, "shop_product.html", _product_ctx(store, product, form, request))
                    discount, code = c.discount_for(unit * d["quantity"]), c.code
                    c.uses += 1
                    c.save(update_fields=["uses"])
                Order.objects.create(
                coupon_code=code, discount=discount,
                store=store, product=product, product_name=product.name, unit_price=unit,
                quantity=d["quantity"], size=d.get("size", ""), color=d.get("color", ""), customer_name=d["customer_name"].strip(), phone=d["phone"],
                wilaya=d["wilaya"], commune=d["commune"].strip(), address=d["address"].strip(),
                delivery_type=d["delivery_type"],
                delivery_price=store.delivery_price(d["wilaya"], d["delivery_type"], unit * d["quantity"] - discount, force_free=product.free_delivery_for(d["quantity"])),
                )
            return redirect("storefront_thanks", slug=store.slug)
    return render(request, "shop_product.html", _product_ctx(store, product, form, request))


def storefront_thanks(request, slug):
    return render(request, "shop_thanks.html", {"store": _store_or_404(slug)})


def product_image(request, pk):
    img = get_object_or_404(ProductImage.objects.select_related("product__store"), pk=pk)
    owner = request.user.is_authenticated and img.product.store.owner_id == request.user.id
    if not img.product.active and not owner:
        raise Http404
    response = HttpResponse(bytes(img.data), content_type="image/jpeg")
    response["Cache-Control"] = "public, max-age=86400"
    response["X-Content-Type-Options"] = "nosniff"
    return response


LOGIN_MAX_FAILS = 5
LOGIN_WINDOW = 15 * 60


def _client_ip(request):
    xff = request.META.get("HTTP_X_FORWARDED_FOR", "")
    return (xff.split(",")[0].strip() if xff else request.META.get("REMOTE_ADDR", "")) or "?"


class LimitedLoginView(auth_views.LoginView):
    """Login that locks an email (and an IP) for 15 minutes after 5 wrong attempts."""
    template_name = "auth_login.html"
    redirect_authenticated_user = True

    def _keys(self, request):
        email = (request.POST.get("username") or "").strip().lower()[:80]
        return [f"lf:e:{email}", f"lf:i:{_client_ip(request)}"], (email, _client_ip(request))

    def post(self, request, *args, **kwargs):
        keys, _ = self._keys(request)
        if cache.get(keys[0], 0) >= LOGIN_MAX_FAILS or cache.get(keys[1], 0) >= LOGIN_MAX_FAILS * 4:
            form = self.get_form()
            form.add_error(None, "محاولات كثيرة خاطئة. انتظر 15 دقيقة ثم حاول من جديد.")
            return self.render_to_response(self.get_context_data(form=form), status=429)
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        keys, _ = self._keys(self.request)
        for k in keys:
            try:
                cache.add(k, 0, LOGIN_WINDOW)
                cache.incr(k)
            except ValueError:
                cache.set(k, 1, LOGIN_WINDOW)
        return super().form_invalid(form)

    def form_valid(self, form):
        keys, _ = self._keys(self.request)
        cache.delete_many(keys[:1])
        return super().form_valid(form)


def terms(request):
    return render(request, "legal_terms.html")


def privacy(request):
    return render(request, "legal_privacy.html")


class ResetView(auth_views.PasswordResetView):
    """Password reset request; rate limited so it cannot be used to spam inboxes."""
    template_name = "pw_reset_form.html"
    email_template_name = "pw_reset_email.txt"
    subject_template_name = "pw_reset_subject.txt"
    success_url = reverse_lazy("password_reset_done")

    def dispatch(self, request, *args, **kwargs):
        if not settings.EMAIL_ENABLED:
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        key = f"pr:{_client_ip(self.request)}"
        n = cache.get(key, 0)
        if n >= 5:
            form.add_error(None, "طلبات كثيرة. حاول بعد ساعة.")
            return self.form_invalid(form)
        cache.set(key, n + 1, 3600)
        return super().form_valid(form)
