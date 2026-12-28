import re

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from .images import ImageError, process_image
from .models import (HEX_RE, PRODUCT_COLORS, WILAYA_CHOICES, BlockedPhone, Category, Product, ProductImage,
                     Store, StoreMedia, Coupon, QuantityOffer)

User = get_user_model()
PHONE_RE = re.compile(r"^0[567]\d{8}$")
SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def normalize_phone(value):
    return re.sub(r"[\s.\-]", "", value or "")


class LoginForm(AuthenticationForm):
    username = forms.EmailField(label="البريد الإلكتروني", widget=forms.EmailInput(attrs={"autocomplete": "email"}))
    password = forms.CharField(label="كلمة المرور", widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}))

    def clean_username(self):
        return self.cleaned_data["username"].strip().lower()


class SignupForm(forms.Form):
    store_name = forms.CharField(label="اسم المتجر", max_length=60)
    store_slug = forms.CharField(
        label="رابط المتجر", min_length=3, max_length=40,
        help_text="بالحروف اللاتينية الصغيرة والأرقام والشرطة فقط، مثل: my-shop",
        widget=forms.TextInput(attrs={"dir": "ltr", "autocapitalize": "none"}),
    )
    email = forms.EmailField(label="البريد الإلكتروني", widget=forms.EmailInput(attrs={"dir": "ltr"}))
    password1 = forms.CharField(label="كلمة المرور", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))
    password2 = forms.CharField(label="تأكيد كلمة المرور", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    def clean_store_name(self):
        return self.cleaned_data["store_name"].strip()

    def clean_store_slug(self):
        slug = self.cleaned_data["store_slug"].strip().lower()
        if not SLUG_RE.match(slug):
            raise ValidationError("استعمل حروفاً لاتينية صغيرة وأرقاماً وشرطة بينها فقط.")
        if Store.objects.filter(slug=slug).exists():
            raise ValidationError("هذا الرابط مستعمل، اختر رابطاً آخر.")
        return slug

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(username=email).exists():
            raise ValidationError("يوجد حساب بهذا البريد.")
        return email

    def clean(self):
        data = super().clean()
        p1, p2 = data.get("password1"), data.get("password2")
        if p1 and p2:
            if p1 != p2:
                self.add_error("password2", "كلمتا المرور غير متطابقتين.")
            else:
                try:
                    validate_password(p1)
                except ValidationError as exc:
                    self.add_error("password1", exc)
        return data


class StoreSettingsForm(forms.ModelForm):
    logo = forms.FileField(label="شعار المتجر", required=False,
                           widget=forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}))
    cover = forms.FileField(label="صورة الغلاف", required=False,
                            widget=forms.FileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}))
    phone = forms.CharField(label="رقم هاتف المتجر (يظهر للزبائن)", required=False, max_length=20,
                            widget=forms.TextInput(attrs={"dir": "ltr", "inputmode": "tel", "placeholder": "05XXXXXXXX"}))
    remove_logo = forms.BooleanField(label="حذف الشعار", required=False)
    remove_cover = forms.BooleanField(label="حذف الغلاف", required=False)

    class Meta:
        model = Store
        fields = ["name", "color", "phone", "show_buyers"]

    def clean_phone(self):
        raw = self.cleaned_data.get("phone") or ""
        if not raw.strip():
            return ""
        phone = normalize_phone(raw)
        if not PHONE_RE.match(phone):
            raise ValidationError("أدخل رقماً صحيحاً من 10 أرقام يبدأ بـ 05 أو 06 أو 07.")
        return phone

    def _image(self, name, max_side):
        f = self.cleaned_data.get(name)
        if not f:
            return None
        try:
            return process_image(f, max_side=max_side)
        except ImageError as e:
            self.add_error(name, str(e))
            return None

    def clean(self):
        data = super().clean()
        self._logo = self._image("logo", 400)
        self._cover = self._image("cover", 1600)
        return data

    def save(self, commit=True):
        store = super().save(commit=commit)
        media, _ = StoreMedia.objects.get_or_create(store=store)
        changed = False
        if self._logo:
            media.logo, store.has_logo, changed = self._logo, True, True
        elif self.cleaned_data.get("remove_logo"):
            media.logo, store.has_logo, changed = None, False, True
        if self._cover:
            media.cover, store.has_cover, changed = self._cover, True, True
        elif self.cleaned_data.get("remove_cover"):
            media.cover, store.has_cover, changed = None, False, True
        if changed:
            media.save()
            store.media_v += 1
            store.save(update_fields=["has_logo", "has_cover", "media_v"])
        return store

    def clean_color(self):
        color = (self.cleaned_data["color"] or "").upper()
        if not HEX_RE.match(color):
            raise ValidationError("لون غير صالح.")
        if not self.instance.color_allowed(color):
            raise ValidationError("هذا اللون غير متاح في باقتك.")
        return color


PRESET_SIZES = ["XS", "S", "M", "L", "XL", "XXL", "3XL"]
SIZE_RE = re.compile(r"^[\w\-\./ ]{1,10}$")
MAX_SIZES = 20


COLOR_RE = re.compile(r"^[\w\- ]{1,15}$")
MAX_COLORS = 20


class SwatchCheckbox(forms.CheckboxSelectMultiple):
    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        opt = super().create_option(name, value, label, selected, index, subindex, attrs)
        opt["attrs"]["hexval"] = dict(PRODUCT_COLORS).get(value, "")
        return opt


class SwatchRadio(forms.RadioSelect):
    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        opt = super().create_option(name, value, label, selected, index, subindex, attrs)
        opt["attrs"]["hexval"] = dict(PRODUCT_COLORS).get(value, "")
        return opt


class MultipleFileInput(forms.FileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleFileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}))
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        single = super().clean
        if isinstance(data, (list, tuple)):
            return [single(d, initial) for d in data if d]
        return [single(data, initial)] if data else []


class ProductForm(forms.ModelForm):
    images = MultipleFileField(label="صور المنتج", required=False)
    sizes_preset = forms.MultipleChoiceField(
        label="المقاسات", required=False, choices=[(x, x) for x in PRESET_SIZES],
        widget=forms.CheckboxSelectMultiple)
    sizes_extra = forms.CharField(
        label="مقاسات أخرى", required=False, max_length=150,
        help_text="افصل بينها بفاصلة، مثل: 38, 40, 42",
        widget=forms.TextInput(attrs={"dir": "ltr"}))

    colors_preset = forms.MultipleChoiceField(
        label="الألوان", required=False, choices=[(n, n) for n, _ in PRODUCT_COLORS], widget=SwatchCheckbox)
    colors_extra = forms.CharField(
        label="ألوان أخرى", required=False, max_length=200,
        help_text="افصل بينها بفاصلة، مثل: فستقي, نبيتي")

    offer1_qty = forms.IntegerField(required=False, min_value=2, max_value=20)
    offer1_price = forms.IntegerField(required=False, min_value=1, max_value=10000000)
    offer2_qty = forms.IntegerField(required=False, min_value=2, max_value=20)
    offer2_price = forms.IntegerField(required=False, min_value=1, max_value=10000000)
    offer3_qty = forms.IntegerField(required=False, min_value=2, max_value=20)
    offer3_price = forms.IntegerField(required=False, min_value=1, max_value=10000000)

    class Meta:
        model = Product
        fields = ["name", "category", "description", "price", "old_price", "stock", "free_delivery_qty", "active"]
        widgets = {"description": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, store=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.store = store
        self.fields["category"].queryset = Category.objects.filter(store=store) if store else Category.objects.none()
        self.fields["category"].empty_label = "بدون فئة"
        self.fields["category"].label = "الفئة"
        self.fields["category"].required = False
        self.fields["free_delivery_qty"].required = False
        self.fields["free_delivery_qty"].widget.attrs.update({"min": 2, "max": 20})
        self.fields["free_delivery_qty"].help_text = "مثلاً 3: إذا اشترى الزبون 3 قطع فأكثر يصبح التوصيل مجانياً. اتركها فارغة لعدم تفعيل العرض."
        self.fields["stock"].help_text = "اتركها فارغة إذا كانت الكمية غير محدودة."
        self.processed_images = []
        self.removed_ids = []
        if self.instance.pk:
            for i, o in enumerate(self.instance.quantity_offers.all()[:3], 1):
                self.initial[f"offer{i}_qty"], self.initial[f"offer{i}_price"] = o.min_qty, o.unit_price
            current = [x for x in self.instance.size_list]
            self.initial["sizes_preset"] = [x for x in current if x in PRESET_SIZES]
            self.initial["sizes_extra"] = ", ".join(x for x in current if x not in PRESET_SIZES)
            cur_colors = [c["name"] for c in self.instance.color_list]
            known = {n for n, _ in PRODUCT_COLORS}
            self.initial["colors_preset"] = [c for c in cur_colors if c in known]
            self.initial["colors_extra"] = ", ".join(c for c in cur_colors if c not in known)

    @property
    def existing_images(self):
        return list(self.instance.images.all()) if self.instance.pk else []

    def clean_price(self):
        price = self.cleaned_data["price"]
        if price < 1:
            raise ValidationError("أدخل سعراً أكبر من صفر.")
        return price

    def clean_free_delivery_qty(self):
        v = self.cleaned_data.get("free_delivery_qty")
        if v is not None and not 2 <= v <= 20:
            raise ValidationError("اكتب كمية بين 2 و 20، أو اتركها فارغة.")
        return v or None

    def clean_old_price(self):
        return self.cleaned_data.get("old_price") or None

    def clean_sizes_extra(self):
        raw = self.cleaned_data["sizes_extra"] or ""
        items = [x.strip().upper() for x in re.split(r"[,،]", raw) if x.strip()]
        for item in items:
            if not SIZE_RE.match(item):
                raise ValidationError("كل مقاس يجب أن يكون قصيراً (حتى 10 رموز).")
        return items

    def clean_colors_extra(self):
        raw = self.cleaned_data["colors_extra"] or ""
        items = [x.strip() for x in re.split(r"[,،]", raw) if x.strip()]
        for item in items:
            if not COLOR_RE.match(item):
                raise ValidationError("اسم اللون يجب أن يكون قصيراً (حتى 15 حرفاً) وبلا رموز.")
        return items

    def clean(self):
        data = super().clean()
        order = [n for n, _ in PRODUCT_COLORS]
        colors = [c for c in order if c in (data.get("colors_preset") or [])] + (data.get("colors_extra") or [])
        colors = list(dict.fromkeys(colors))
        if len(colors) > MAX_COLORS:
            self.add_error("colors_extra", f"الحد الأقصى {MAX_COLORS} لوناً.")
        data["colors_final"] = colors
        preset = [x for x in PRESET_SIZES if x in (data.get("sizes_preset") or [])]
        extra = data.get("sizes_extra") or []
        sizes = list(dict.fromkeys(preset + extra))
        if len(sizes) > MAX_SIZES:
            self.add_error("sizes_extra", f"الحد الأقصى {MAX_SIZES} مقاساً.")
        old, price = data.get("old_price"), data.get("price")
        if old and price and old <= price:
            self.add_error("old_price", "السعر قبل التخفيض يجب أن يكون أكبر من السعر الحالي.")
        data["sizes_final"] = sizes
        offers = []
        for i in (1, 2, 3):
            q, pr = data.get(f"offer{i}_qty"), data.get(f"offer{i}_price")
            if q is None and pr is None:
                continue
            if q is None or pr is None:
                self.add_error(f"offer{i}_qty", "اكتب الكمية والسعر معاً، أو اتركهما فارغين.")
                continue
            if price and pr >= price:
                self.add_error(f"offer{i}_price", "سعر العرض يجب أن يكون أقل من السعر الأصلي للقطعة.")
                continue
            offers.append((q, pr))
        offers.sort()
        if len({q for q, _ in offers}) != len(offers):
            self.add_error("offer1_qty", "لا تكرر نفس الكمية في عرضين.")
        for (q1, p1), (q2, p2) in zip(offers, offers[1:]):
            if p2 >= p1:
                self.add_error("offer1_qty", "كلما زادت الكمية يجب أن ينخفض سعر القطعة.")
                break
        data["offers_final"] = offers
        return data

    def clean_images(self):
        files = self.cleaned_data.get("images") or []
        if not files and not self.removed_ids_from_post():
            return []
        existing = self.existing_images
        removed = set(self.removed_ids_from_post()) & {i.pk for i in existing}
        kept = len(existing) - len(removed)
        limit = self.store.image_limit() if self.store else 1
        if kept + len(files) > limit:
            raise ValidationError(f"باقتك تسمح بـ {limit} صور لكل منتج. يمكنك حذف صورة قديمة أو ترقية باقتك.")
        out = []
        for f in files:
            try:
                out.append(process_image(f))
            except ImageError as exc:
                raise ValidationError(str(exc))
        self.processed_images = out
        self.removed_ids = list(removed)
        return files

    def removed_ids_from_post(self):
        ids = []
        for x in self.data.getlist("remove_images") if hasattr(self.data, "getlist") else []:
            if str(x).isdigit():
                ids.append(int(x))
        return ids

    def save(self, commit=True):
        product = super().save(commit=False)
        product.sizes = ",".join(self.cleaned_data.get("sizes_final", []))
        product.colors = ",".join(self.cleaned_data.get("colors_final", []))
        if commit:
            product.save()
            self.save_images(product)
            self.save_offers(product)
        return product

    def save_offers(self, product):
        product.quantity_offers.all().delete()
        for q, pr in self.cleaned_data.get("offers_final", []):
            QuantityOffer.objects.create(product=product, min_qty=q, unit_price=pr)

    def save_images(self, product):
        if self.removed_ids:
            ProductImage.objects.filter(product=product, pk__in=self.removed_ids).delete()
        base = product.images.count()
        for n, data in enumerate(self.processed_images):
            ProductImage.objects.create(product=product, data=data, order=base + n)


class OrderForm(forms.Form):
    customer_name = forms.CharField(label="الاسم الكامل", max_length=80)
    phone = forms.CharField(label="رقم الهاتف", widget=forms.TextInput(attrs={
        "dir": "ltr", "inputmode": "tel", "placeholder": "05XXXXXXXX"}))
    wilaya = forms.ChoiceField(label="الولاية", choices=[("", "اختر الولاية")] + WILAYA_CHOICES)
    commune = forms.CharField(label="البلدية", max_length=60)
    address = forms.CharField(label="العنوان (اختياري)", max_length=200, required=False)
    quantity = forms.IntegerField(label="الكمية", min_value=1, max_value=20, initial=1)
    coupon = forms.CharField(label="كود التخفيض (اختياري)", max_length=20, required=False,
                             widget=forms.TextInput(attrs={"dir": "ltr", "autocomplete": "off", "placeholder": "CODE"}))
    delivery_type = forms.ChoiceField(
        label="التوصيل", choices=[("home", "للمنزل"), ("office", "لمكتب التوصيل")],
        widget=forms.RadioSelect, initial="home")

    def __init__(self, *args, sizes=None, colors=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.has_sizes = bool(sizes)
        if sizes:
            self.fields["size"] = forms.ChoiceField(
                label="المقاس", choices=[(x, x) for x in sizes], widget=forms.RadioSelect)
        if colors:
            self.fields["color"] = forms.ChoiceField(
                label="اللون", choices=[(x, x) for x in colors], widget=SwatchRadio)
        order = ["customer_name", "phone", "wilaya", "commune", "address", "color", "size", "quantity", "delivery_type", "coupon"]
        self.order_fields([f for f in order if f in self.fields])

    def clean_phone(self):
        phone = normalize_phone(self.cleaned_data["phone"])
        if not PHONE_RE.match(phone):
            raise ValidationError("أدخل رقماً صحيحاً من 10 أرقام يبدأ بـ 05 أو 06 أو 07.")
        return phone


class BlockedPhoneForm(forms.ModelForm):
    class Meta:
        model = BlockedPhone
        fields = ["phone"]
        widgets = {"phone": forms.TextInput(attrs={"dir": "ltr", "placeholder": "05XXXXXXXX"})}
        labels = {"phone": "رقم الهاتف"}

    def clean_phone(self):
        phone = normalize_phone(self.cleaned_data["phone"])
        if not PHONE_RE.match(phone):
            raise ValidationError("أدخل رقماً صحيحاً من 10 أرقام يبدأ بـ 05 أو 06 أو 07.")
        return phone


class CouponForm(forms.ModelForm):
    class Meta:
        model = Coupon
        fields = ["code", "kind", "value", "max_uses"]
        widgets = {"code": forms.TextInput(attrs={"dir": "ltr", "placeholder": "RAMADAN10"})}

    def __init__(self, *args, store=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.store = store

    def clean_code(self):
        code = (self.cleaned_data["code"] or "").strip().upper()
        if not re.match(r"^[A-Z0-9_\-]{3,20}$", code):
            raise ValidationError("الكود: 3 إلى 20 حرفاً إنجليزياً أو أرقاماً (بدون مسافات).")
        if self.store and Coupon.objects.filter(store=self.store, code=code).exists():
            raise ValidationError("هذا الكود موجود عندك.")
        return code

    def clean(self):
        data = super().clean()
        v, kind = data.get("value"), data.get("kind")
        if v is not None:
            if v < 1:
                self.add_error("value", "أدخل قيمة أكبر من 0.")
            elif kind == Coupon.PERCENT and v > 90:
                self.add_error("value", "النسبة لا تتجاوز 90%.")
            elif v > 1000000:
                self.add_error("value", "قيمة كبيرة جداً.")
        return data


MAX_CATEGORIES = 30


class CategoryForm(forms.Form):
    name = forms.CharField(label="اسم الفئة", max_length=40, widget=forms.TextInput(attrs={"placeholder": "مثال: أحذية"}))

    def __init__(self, *args, store=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.store = store

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if not name:
            raise ValidationError("اكتب اسم الفئة.")
        if self.store.categories.filter(name__iexact=name).exists():
            raise ValidationError("هذه الفئة موجودة.")
        if self.store.categories.count() >= MAX_CATEGORIES:
            raise ValidationError(f"الحد الأقصى {MAX_CATEGORIES} فئة.")
        return name
