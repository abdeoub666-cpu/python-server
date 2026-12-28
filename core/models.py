import re
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

PLAN_FREE = "free"
PLAN_WEEKLY = "weekly"
PLAN_WEEKLY_PLUS = "weekly_plus"
PLAN_MONTHLY_LITE = "monthly_lite"
PLAN_MONTHLY = "monthly"

# One place that defines every plan limit. The views read these values,
# so changing a number here changes the whole platform.
# "dzd" is the price in dinars. Order below = order shown to merchants (also the plan "rank").
PLANS = {
    PLAN_FREE: {
        "name": "المجانية", "tagline": "للتجربة والبداية", "dzd": 0,
        "max_products": 5, "colors": 4, "custom_color": False, "export": False, "blacklist": False,
        "stats": 1, "images": 1, "days": None,
    },
    PLAN_WEEKLY: {
        "name": "الأسبوعية", "tagline": "لتجربة مميزات أكثر (مرة واحدة)", "dzd": 250,
        "max_products": 30, "colors": 12, "custom_color": False, "export": True, "blacklist": False,
        "stats": 2, "images": 3, "days": 7,
    },
    PLAN_WEEKLY_PLUS: {
        "name": "الأسبوعية المميزة", "tagline": "أسبوع بمميزات أقوى", "dzd": 350,
        "max_products": 60, "colors": 12, "custom_color": False, "export": True, "blacklist": True,
        "stats": 2, "images": 5, "days": 7,
    },
    PLAN_MONTHLY_LITE: {
        "name": "الشهرية الأساسية", "tagline": "شهر كامل بسعر مخفف", "dzd": 600,
        "max_products": 100, "colors": 12, "custom_color": False, "export": True, "blacklist": True,
        "stats": 2, "images": 6, "days": 30,
    },
    PLAN_MONTHLY: {
        "name": "الشهرية", "tagline": "بكل المميزات القوية", "dzd": 1250,
        "max_products": None, "colors": 12, "custom_color": True, "export": True, "blacklist": True,
        "stats": 3, "images": 8, "days": 30,
    },
}
for _p in PLANS.values():
    _p["price"] = f"{_p['dzd']} دج"
PLAN_RANK = {key: n for n, key in enumerate(PLANS)}

PRESET_COLORS = [
    ("#2563EB", "أزرق"), ("#15803D", "أخضر"), ("#7C3AED", "بنفسجي"),
    ("#E11D48", "وردي"), ("#0F766E", "أخضر مزرق"), ("#C2410C", "برتقالي داكن"),
    ("#0F172A", "أسود مزرق"), ("#B45309", "عنبري"), ("#BE185D", "فوشيا"),
    ("#4338CA", "نيلي"), ("#0369A1", "أزرق سماوي"), ("#4D7C0F", "زيتوني"),
]

WILAYAS = [
    "أدرار", "الشلف", "الأغواط", "أم البواقي", "باتنة", "بجاية", "بسكرة", "بشار",
    "البليدة", "البويرة", "تمنراست", "تبسة", "تلمسان", "تيارت", "تيزي وزو", "الجزائر",
    "الجلفة", "جيجل", "سطيف", "سعيدة", "سكيكدة", "سيدي بلعباس", "عنابة", "قالمة",
    "قسنطينة", "المدية", "مستغانم", "المسيلة", "معسكر", "ورقلة", "وهران", "البيض",
    "إليزي", "برج بوعريريج", "بومرداس", "الطارف", "تندوف", "تيسمسيلت", "الوادي",
    "خنشلة", "سوق أهراس", "تيبازة", "ميلة", "عين الدفلى", "النعامة", "عين تموشنت",
    "غرداية", "غليزان", "تيميمون", "برج باجي مختار", "أولاد جلال", "بني عباس",
    "عين صالح", "عين قزام", "تقرت", "جانت", "المغير", "المنيعة",
]
WILAYA_CHOICES = [(f"{i:02d} - {name}", f"{i:02d} - {name}") for i, name in enumerate(WILAYAS, start=1)]


class Store(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="store")
    name = models.CharField("اسم المتجر", max_length=60)
    slug = models.SlugField("رابط المتجر", max_length=40, unique=True)
    color = models.CharField(max_length=7, default=PRESET_COLORS[0][0])
    plan = models.CharField(max_length=20, choices=[(k, v["name"]) for k, v in PLANS.items()], default=PLAN_FREE)
    plan_expires_at = models.DateTimeField(null=True, blank=True)
    weekly_used = models.BooleanField("استعمل الباقة الأسبوعية", default=False)
    delivery_home = models.PositiveIntegerField("سعر التوصيل للمنزل (افتراضي)", default=0)
    delivery_office = models.PositiveIntegerField("سعر التوصيل لمكتب التوصيل (افتراضي)", default=0)
    free_delivery_over = models.PositiveIntegerField("توصيل مجاني فوق مبلغ", null=True, blank=True)
    phone = models.CharField("هاتف المتجر", max_length=10, blank=True)
    show_buyers = models.BooleanField("إظهار عدد المشترين للزبائن", default=False)
    has_logo = models.BooleanField(default=False)
    has_cover = models.BooleanField(default=False)
    media_v = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name

    @property
    def wa_number(self):
        return "213" + self.phone[1:] if self.phone else ""

    def delivery_table(self):
        """{wilaya: (home, office)} with the store defaults filled in."""
        rates = {r.wilaya: r for r in self.delivery_rates.all()}
        out = {}
        for key, _ in WILAYA_CHOICES:
            r = rates.get(key)
            home = r.home_price if r and r.home_price is not None else self.delivery_home
            office = r.office_price if r and r.office_price is not None else self.delivery_office
            out[key] = (home, office)
        return out

    def delivery_price(self, wilaya, kind, subtotal, force_free=False):
        if force_free or (self.free_delivery_over and subtotal >= self.free_delivery_over):
            return 0
        home, office = self.delivery_table().get(wilaya, (self.delivery_home, self.delivery_office))
        return office if kind == "office" else home

    @property
    def effective_plan(self):
        """The plan that really applies now. An expired paid plan counts as free."""
        if self.plan != PLAN_FREE:
            if not self.plan_expires_at or self.plan_expires_at <= timezone.now():
                return PLAN_FREE
        return self.plan

    @property
    def rules(self):
        return PLANS[self.effective_plan]

    @property
    def plan_name(self):
        return self.rules["name"]

    @property
    def days_left(self):
        if self.effective_plan == PLAN_FREE or not self.plan_expires_at:
            return None
        return max(0, (self.plan_expires_at - timezone.now()).days + 1)

    # ---- colors
    def allowed_colors(self):
        return PRESET_COLORS[: self.rules["colors"]]

    def color_allowed(self, hex_value):
        if not HEX_RE.match(hex_value or ""):
            return False
        if self.rules["custom_color"]:
            return True
        return hex_value.upper() in [c[0] for c in self.allowed_colors()]

    @property
    def display_color(self):
        """Color used on the public store. Falls back to the default if the plan no longer allows it."""
        return self.color if self.color_allowed(self.color) else PRESET_COLORS[0][0]

    @property
    def on_color(self):
        """Readable text color (white or dark) on top of the store color."""
        h = self.display_color.lstrip("#")
        r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
        luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255
        return "#0F172A" if luminance > 0.6 else "#FFFFFF"

    # ---- products
    def image_limit(self):
        return self.rules["images"]

    def product_limit(self):
        return self.rules["max_products"]

    def can_add_product(self):
        limit = self.product_limit()
        return limit is None or self.products.count() < limit

    # ---- plans
    def activate(self, plan):
        """Activate a paid plan (called by the admin after payment is confirmed)."""
        now = timezone.now()
        if plan not in PLANS or plan == PLAN_FREE:
            raise ValueError("باقة غير معروفة.")
        current = self.effective_plan
        if current != PLAN_FREE and PLAN_RANK[plan] < PLAN_RANK[current]:
            raise ValueError(f"المتجر مشترك حالياً في باقة أقوى ({PLANS[current]['name']}).")
        if plan == PLAN_WEEKLY:
            if self.weekly_used:
                raise ValueError("الباقة الأسبوعية تُستعمل مرة واحدة فقط لكل متجر.")
            self.weekly_used = True
        # renewing the same plan extends it; an upgrade starts now
        start = self.plan_expires_at if (current == plan and self.plan_expires_at) else now
        self.plan = plan
        self.plan_expires_at = start + timedelta(days=PLANS[plan]["days"])
        self.save()


PRODUCT_COLORS = [
    ("أسود", "#111827"), ("أبيض", "#FFFFFF"), ("رمادي", "#9CA3AF"), ("بيج", "#E7D3B1"),
    ("بني", "#7C4A2D"), ("أحمر", "#DC2626"), ("وردي", "#EC4899"), ("برتقالي", "#F97316"),
    ("أصفر", "#FACC15"), ("أخضر", "#16A34A"), ("زيتي", "#5B6B2F"), ("سماوي", "#38BDF8"),
    ("أزرق", "#2563EB"), ("كحلي", "#1E3A8A"), ("بنفسجي", "#7C3AED"), ("ذهبي", "#CA8A04"),
]
PRODUCT_COLOR_HEX = dict(PRODUCT_COLORS)


class Category(models.Model):
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="categories")
    name = models.CharField("اسم الفئة", max_length=40)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("store", "name")]
        ordering = ["name", "id"]
        verbose_name_plural = "categories"

    def __str__(self):
        return self.name


class Product(models.Model):
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="products")
    category = models.ForeignKey(Category, null=True, blank=True, on_delete=models.SET_NULL, related_name="products")
    name = models.CharField("اسم المنتج", max_length=120)
    description = models.TextField("الوصف", blank=True)
    price = models.PositiveIntegerField("السعر (دج)")
    image_url = models.URLField("رابط الصورة", blank=True, max_length=500)  # old field, no longer used in forms
    old_price = models.PositiveIntegerField("السعر قبل التخفيض (اختياري)", null=True, blank=True)
    sizes = models.CharField("المقاسات", max_length=200, blank=True)
    colors = models.CharField("الألوان", max_length=300, blank=True)
    active = models.BooleanField("ظاهر في المتجر", default=True)
    stock = models.PositiveIntegerField("الكمية في المخزون", null=True, blank=True)
    free_delivery_qty = models.PositiveSmallIntegerField("توصيل مجاني عند شراء كمية", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.name

    def unit_price_for(self, qty):
        """Price of ONE piece when buying `qty` pieces (optional quantity offers)."""
        price = self.price
        for o in sorted(self.quantity_offers.all(), key=lambda o: o.min_qty):
            if qty >= o.min_qty:
                price = o.unit_price
        return price

    def buyers_count(self):
        """Real number of customers who ordered this product (cancelled / returned orders are not counted)."""
        if hasattr(self, "buyers_n"):
            return self.buyers_n
        return self.orders.exclude(status__in=[Order.CANCELLED, Order.RETURNED]).count()

    @property
    def buyers_text(self):
        n = self.buyers_count()
        if n <= 0:
            return ""
        if n == 1:
            return "اشترى هذا المنتج شخص واحد"
        if n == 2:
            return "اشترى هذا المنتج شخصان"
        return f"اشترى هذا المنتج {n} أشخاص" if n <= 10 else f"اشترى هذا المنتج {n} شخصاً"

    def free_delivery_for(self, qty):
        return bool(self.free_delivery_qty and qty >= self.free_delivery_qty)

    @property
    def sold_out(self):
        return self.stock is not None and self.stock <= 0

    @property
    def low_stock(self):
        return self.stock is not None and 0 < self.stock <= 5

    @property
    def discount_percent(self):
        if self.old_price and self.old_price > self.price:
            return round((self.old_price - self.price) * 100 / self.old_price)
        return 0

    @property
    def color_list(self):
        return [{"name": n, "hex": PRODUCT_COLOR_HEX.get(n, "")} for n in self.colors.split(",") if n]

    @property
    def size_list(self):
        return [x for x in self.sizes.split(",") if x]

    def save(self, *args, **kwargs):
        # Second line of defense: the plan limit is enforced here, not only in the page.
        if self._state.adding and not self.store.can_add_product():
            raise ValidationError("وصلت إلى الحد الأقصى للمنتجات في باقتك.")
        super().save(*args, **kwargs)


class Order(models.Model):
    NEW, CONFIRMING, SHIPPING, DELIVERED, CANCELLED, RETURNED = (
        "new", "confirming", "shipping", "delivered", "cancelled", "returned")
    STATUS_CHOICES = [
        (NEW, "جديد"), (CONFIRMING, "قيد التأكيد"), (SHIPPING, "قيد التوصيل"),
        (DELIVERED, "تم التسليم"), (CANCELLED, "ملغى"), (RETURNED, "مرتجع"),
    ]
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="orders")
    product = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True, blank=True, related_name="orders")
    product_name = models.CharField(max_length=120)
    unit_price = models.PositiveIntegerField()
    quantity = models.PositiveSmallIntegerField(default=1)
    size = models.CharField(max_length=20, blank=True)
    color = models.CharField(max_length=30, blank=True)
    customer_name = models.CharField(max_length=80)
    phone = models.CharField(max_length=10)
    wilaya = models.CharField(max_length=40)
    commune = models.CharField(max_length=60)
    address = models.CharField(max_length=200, blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=NEW)
    delivery_type = models.CharField(max_length=6, default="home")
    delivery_price = models.PositiveIntegerField(default=0)
    coupon_code = models.CharField(max_length=20, blank=True)
    discount = models.PositiveIntegerField(default=0)

    # one-click flow: new -> confirming -> shipping -> delivered
    FLOW = {NEW: (CONFIRMING, "قيد التأكيد"), CONFIRMING: (SHIPPING, "قيد التوصيل"), SHIPPING: (DELIVERED, "تم التسليم")}

    @property
    def next_step(self):
        return self.FLOW.get(self.status)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    @property
    def subtotal(self):
        return self.unit_price * self.quantity

    @property
    def total(self):
        return max(0, self.subtotal - self.discount) + self.delivery_price

    @property
    def delivery_label(self):
        return "لمكتب التوصيل" if self.delivery_type == "office" else "للمنزل"


class Coupon(models.Model):
    PERCENT, FIXED = "percent", "fixed"
    KIND_CHOICES = [(PERCENT, "نسبة مئوية %"), (FIXED, "مبلغ ثابت (دج)")]
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="coupons")
    code = models.CharField("الكود", max_length=20)
    kind = models.CharField("نوع التخفيض", max_length=8, choices=KIND_CHOICES, default=PERCENT)
    value = models.PositiveIntegerField("قيمة التخفيض")
    max_uses = models.PositiveIntegerField("أقصى عدد استعمالات (اختياري)", null=True, blank=True)
    uses = models.PositiveIntegerField(default=0)
    active = models.BooleanField("مفعّل", default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("store", "code")]
        ordering = ["-created_at"]

    @property
    def available(self):
        return self.active and (self.max_uses is None or self.uses < self.max_uses)

    def discount_for(self, subtotal):
        d = subtotal * self.value // 100 if self.kind == self.PERCENT else self.value
        return min(d, subtotal)

    @property
    def label(self):
        return f"{self.value}%" if self.kind == self.PERCENT else f"{self.value} دج"


class StoreMedia(models.Model):
    """Logo and cover pictures live in their own table so they are not loaded on every request."""
    store = models.OneToOneField(Store, on_delete=models.CASCADE, related_name="media")
    logo = models.BinaryField(null=True, blank=True)
    cover = models.BinaryField(null=True, blank=True)


class DeliveryRate(models.Model):
    """Per-wilaya delivery price. A blank price means: use the store default."""
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="delivery_rates")
    wilaya = models.CharField(max_length=40)
    home_price = models.PositiveIntegerField(null=True, blank=True)
    office_price = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        unique_together = [("store", "wilaya")]


class BlockedPhone(models.Model):
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="blocked_phones")
    phone = models.CharField(max_length=10)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("store", "phone")]
        ordering = ["-created_at"]


class QuantityOffer(models.Model):
    """Optional offer: from `min_qty` pieces the price of each piece drops to `unit_price`."""
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="quantity_offers")
    min_qty = models.PositiveSmallIntegerField()
    unit_price = models.PositiveIntegerField()

    class Meta:
        ordering = ["min_qty"]
        unique_together = [("product", "min_qty")]


class ProductImage(models.Model):
    """Product pictures are stored in the database (resized JPEG), because the free Render disk is wiped on every restart."""
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="images")
    data = models.BinaryField()
    order = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["order", "id"]
