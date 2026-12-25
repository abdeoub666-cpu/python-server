import re

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from .models import HEX_RE, WILAYA_CHOICES, BlockedPhone, Product, Store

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
    class Meta:
        model = Store
        fields = ["name", "color"]

    def clean_color(self):
        color = (self.cleaned_data["color"] or "").upper()
        if not HEX_RE.match(color):
            raise ValidationError("لون غير صالح.")
        if not self.instance.color_allowed(color):
            raise ValidationError("هذا اللون غير متاح في باقتك.")
        return color


class ProductForm(forms.ModelForm):
    class Meta:
        model = Product
        fields = ["name", "description", "price", "image_url", "active"]
        widgets = {"description": forms.Textarea(attrs={"rows": 4}),
                   "image_url": forms.URLInput(attrs={"dir": "ltr", "placeholder": "https://..."})}

    def clean_price(self):
        price = self.cleaned_data["price"]
        if price < 1:
            raise ValidationError("أدخل سعراً أكبر من صفر.")
        return price


class OrderForm(forms.Form):
    customer_name = forms.CharField(label="الاسم الكامل", max_length=80)
    phone = forms.CharField(label="رقم الهاتف", widget=forms.TextInput(attrs={
        "dir": "ltr", "inputmode": "tel", "placeholder": "05XXXXXXXX"}))
    wilaya = forms.ChoiceField(label="الولاية", choices=[("", "اختر الولاية")] + WILAYA_CHOICES)
    commune = forms.CharField(label="البلدية", max_length=60)
    address = forms.CharField(label="العنوان (اختياري)", max_length=200, required=False)
    quantity = forms.IntegerField(label="الكمية", min_value=1, max_value=20, initial=1)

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
