from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import PLAN_FREE, PLAN_MONTHLY, PLAN_WEEKLY, BlockedPhone, Order, Product, Store

User = get_user_model()


def make_store(email="a@test.com", slug="shop-a", password="Str0ng-pass-123"):
    user = User.objects.create_user(username=email, email=email, password=password)
    return Store.objects.create(owner=user, name=f"Store {slug}", slug=slug), user


ORDER_DATA = {
    "customer_name": "أمين", "phone": "0551234567", "wilaya": "19 - سطيف",
    "commune": "سطيف", "address": "", "quantity": 1, "delivery_type": "home",
}


class SignupTests(TestCase):
    def test_signup_creates_user_and_store(self):
        r = self.client.post(reverse("signup"), {
            "store_name": "متجري", "store_slug": "my-shop", "email": "New@Test.com",
            "password1": "Str0ng-pass-123", "password2": "Str0ng-pass-123"})
        self.assertRedirects(r, reverse("store_settings"))
        store = Store.objects.get(slug="my-shop")
        self.assertEqual(store.owner.email, "new@test.com")
        self.assertEqual(store.effective_plan, PLAN_FREE)

    def test_bad_slug_duplicate_and_weak_password_rejected(self):
        make_store(slug="taken")
        base = {"store_name": "x", "email": "b@test.com", "password1": "Str0ng-pass-123", "password2": "Str0ng-pass-123"}
        for slug in ("taken", "Bad Slug", "ab", "-x-"):
            r = self.client.post(reverse("signup"), {**base, "store_slug": slug})
            self.assertEqual(r.status_code, 200, slug)
        r = self.client.post(reverse("signup"), {**base, "store_slug": "okay", "password1": "123", "password2": "123"})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Store.objects.filter(slug="okay").exists())


class ProductLimitTests(TestCase):
    def setUp(self):
        self.store, self.user = make_store()
        self.client.force_login(self.user)

    def add(self, i):
        return self.client.post(reverse("product_new"), {"name": f"P{i}", "price": 100, "active": "on"})

    def test_free_plan_stops_at_5(self):
        for i in range(5):
            self.assertRedirects(self.add(i), reverse("products"))
        self.assertRedirects(self.add(6), reverse("plan"))
        self.assertEqual(self.store.products.count(), 5)

    def test_limit_also_enforced_in_model(self):
        for i in range(5):
            Product.objects.create(store=self.store, name=f"P{i}", price=1)
        with self.assertRaises(ValidationError):
            Product.objects.create(store=self.store, name="extra", price=1)

    def test_weekly_30_and_monthly_unlimited(self):
        self.store.activate(PLAN_WEEKLY)
        self.assertEqual(self.store.product_limit(), 30)
        for i in range(30):
            Product.objects.create(store=self.store, name=f"P{i}", price=1)
        with self.assertRaises(ValidationError):
            Product.objects.create(store=self.store, name="x", price=1)
        self.store.activate(PLAN_MONTHLY)
        Product.objects.create(store=self.store, name="more", price=1)
        self.assertIsNone(self.store.product_limit())

    def test_price_must_be_positive(self):
        r = self.client.post(reverse("product_new"), {"name": "x", "price": 0})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Product.objects.count(), 0)


class IsolationTests(TestCase):
    """One merchant must never see or change another merchant's data."""

    def setUp(self):
        self.a, self.ua = make_store("a@test.com", "shop-a")
        self.b, self.ub = make_store("b@test.com", "shop-b")
        self.pb = Product.objects.create(store=self.b, name="B product", price=500)
        self.ob = Order.objects.create(store=self.b, product=self.pb, product_name="B product", unit_price=500,
                                       customer_name="زبون", phone="0551111111", wilaya="16 - الجزائر", commune="x")
        self.client.force_login(self.ua)

    def test_cannot_edit_delete_or_change_status_of_other_store(self):
        self.assertEqual(self.client.get(reverse("product_edit", args=[self.pb.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("product_delete", args=[self.pb.pk])).status_code, 404)
        r = self.client.post(reverse("order_status", args=[self.ob.pk]), {"status": "delivered"})
        self.assertEqual(r.status_code, 404)
        self.ob.refresh_from_db()
        self.assertEqual(self.ob.status, Order.NEW)
        self.assertTrue(Product.objects.filter(pk=self.pb.pk).exists())

    def test_orders_page_and_export_show_only_own_orders(self):
        self.assertNotContains(self.client.get(reverse("orders")), "زبون")
        self.a.activate(PLAN_WEEKLY)
        self.assertNotContains(self.client.get(reverse("orders_export")), "زبون")

    def test_dashboard_requires_login(self):
        self.client.logout()
        for name in ("dashboard", "orders", "products", "store_settings", "plan"):
            r = self.client.get(reverse(name))
            self.assertEqual(r.status_code, 302, name)
            self.assertIn("/login/", r["Location"])


class ColorTests(TestCase):
    def setUp(self):
        self.store, self.user = make_store()
        self.client.force_login(self.user)

    def save_color(self, color):
        return self.client.post(reverse("store_settings"), {"name": "N", "color": color})

    def test_free_allows_only_first_4(self):
        self.assertRedirects(self.save_color("#E11D48"), reverse("store_settings"))  # 4th
        self.assertEqual(self.save_color("#0F172A").status_code, 200)  # 7th: locked
        self.assertEqual(self.save_color("#123456").status_code, 200)  # custom: locked
        self.store.refresh_from_db()
        self.assertEqual(self.store.color, "#E11D48")

    def test_weekly_allows_12_but_no_custom(self):
        self.store.activate(PLAN_WEEKLY)
        self.assertRedirects(self.save_color("#4D7C0F"), reverse("store_settings"))
        self.assertEqual(self.save_color("#123456").status_code, 200)

    def test_monthly_allows_custom_and_rejects_garbage(self):
        self.store.activate(PLAN_MONTHLY)
        self.assertRedirects(self.save_color("#123456"), reverse("store_settings"))
        for bad in ("red", "#12345", "#GGGGGG", "javascript:alert(1)", "#123456;x"):
            self.assertEqual(self.save_color(bad).status_code, 200, bad)
        self.store.refresh_from_db()
        self.assertEqual(self.store.color, "#123456")

    def test_color_falls_back_after_plan_expires(self):
        self.store.activate(PLAN_MONTHLY)
        self.save_color("#123456")
        Store.objects.filter(pk=self.store.pk).update(plan_expires_at=timezone.now() - timedelta(days=1))
        self.store.refresh_from_db()
        self.assertEqual(self.store.effective_plan, PLAN_FREE)
        self.assertEqual(self.store.display_color, "#2563EB")


class PlanTests(TestCase):
    def setUp(self):
        self.store, self.user = make_store()

    def test_weekly_only_once(self):
        self.store.activate(PLAN_WEEKLY)
        self.assertEqual(self.store.days_left, 7)
        Store.objects.filter(pk=self.store.pk).update(plan_expires_at=timezone.now() - timedelta(seconds=1))
        self.store.refresh_from_db()
        self.assertEqual(self.store.effective_plan, PLAN_FREE)
        with self.assertRaises(ValueError):
            self.store.activate(PLAN_WEEKLY)

    def test_monthly_renewal_extends_not_resets(self):
        self.store.activate(PLAN_MONTHLY)
        first = self.store.plan_expires_at
        self.store.activate(PLAN_MONTHLY)
        self.assertEqual(self.store.plan_expires_at, first + timedelta(days=30))

    def test_weekly_cannot_replace_active_monthly(self):
        self.store.activate(PLAN_MONTHLY)
        with self.assertRaises(ValueError):
            self.store.activate(PLAN_WEEKLY)

    def test_paid_plan_without_expiry_counts_as_free(self):
        Store.objects.filter(pk=self.store.pk).update(plan=PLAN_MONTHLY, plan_expires_at=None)
        self.store.refresh_from_db()
        self.assertEqual(self.store.effective_plan, PLAN_FREE)

    def test_export_and_blacklist_gated(self):
        self.client.force_login(self.user)
        self.assertRedirects(self.client.get(reverse("orders_export")), reverse("plan"))
        self.assertRedirects(self.client.get(reverse("blocked")), reverse("plan"))
        self.store.activate(PLAN_WEEKLY)
        self.assertEqual(self.client.get(reverse("orders_export")).status_code, 200)
        self.assertRedirects(self.client.get(reverse("blocked")), reverse("plan"))


class StorefrontTests(TestCase):
    def setUp(self):
        self.store, self.user = make_store()
        self.p = Product.objects.create(store=self.store, name="حذاء", price=2500)
        self.hidden = Product.objects.create(store=self.store, name="مخفي", price=1, active=False)
        self.url = reverse("storefront_product", args=[self.store.slug, self.p.pk])

    def test_public_pages(self):
        r = self.client.get(reverse("storefront", args=[self.store.slug]))
        self.assertContains(r, "حذاء")
        self.assertNotContains(r, "مخفي")
        self.assertEqual(self.client.get(reverse("storefront_product", args=[self.store.slug, self.hidden.pk])).status_code, 404)
        self.assertEqual(self.client.get("/s/nope/").status_code, 404)

    def test_order_is_saved_with_snapshot_price(self):
        r = self.client.post(self.url, ORDER_DATA)
        self.assertRedirects(r, reverse("storefront_thanks", args=[self.store.slug]))
        o = Order.objects.get()
        self.assertEqual((o.product_name, o.unit_price, o.total, o.status), ("حذاء", 2500, 2500, Order.NEW))
        self.p.price = 9999
        self.p.save()
        o.refresh_from_db()
        self.assertEqual(o.unit_price, 2500)

    def test_bad_input_rejected(self):
        for change in ({"phone": "12345"}, {"phone": "0451234567"}, {"wilaya": "99 - x"}, {"wilaya": ""},
                       {"quantity": 0}, {"quantity": 500}, {"customer_name": ""}, {"commune": ""}):
            r = self.client.post(self.url, {**ORDER_DATA, **change})
            self.assertEqual(r.status_code, 200, change)
        self.assertEqual(Order.objects.count(), 0)

    def test_phone_spaces_are_normalized(self):
        self.client.post(self.url, {**ORDER_DATA, "phone": "05 51 23 45 67"})
        self.assertEqual(Order.objects.get().phone, "0551234567")

    def test_order_cannot_target_other_stores_product(self):
        other, _ = make_store("c@test.com", "shop-c")
        url = reverse("storefront_product", args=[other.slug, self.p.pk])
        self.assertEqual(self.client.post(url, ORDER_DATA).status_code, 404)

    def test_rate_limit_per_phone(self):
        for _ in range(3):
            self.assertEqual(self.client.post(self.url, ORDER_DATA).status_code, 302)
        self.assertEqual(self.client.post(self.url, ORDER_DATA).status_code, 200)
        self.assertEqual(Order.objects.count(), 3)

    def test_blacklist_only_works_on_monthly(self):
        BlockedPhone.objects.create(store=self.store, phone="0551234567")
        self.assertEqual(self.client.post(self.url, ORDER_DATA).status_code, 302)  # free plan: ignored
        self.store.activate(PLAN_MONTHLY)
        self.assertEqual(self.client.post(self.url, ORDER_DATA).status_code, 200)

    def test_html_in_input_is_escaped(self):
        self.client.post(self.url, {**ORDER_DATA, "customer_name": "<script>alert(1)</script>"})
        self.client.force_login(self.user)
        self.assertNotContains(self.client.get(reverse("orders")), "<script>alert(1)</script>")


class DashboardTests(TestCase):
    def setUp(self):
        self.store, self.user = make_store()
        self.client.force_login(self.user)
        p = Product.objects.create(store=self.store, name="سلعة", price=100)
        for i in range(3):
            Order.objects.create(store=self.store, product=p, product_name="سلعة", unit_price=100, quantity=2,
                                 customer_name="ز", phone="0551111111", wilaya="16 - الجزائر", commune="x",
                                 status=Order.DELIVERED if i == 0 else Order.NEW)

    def test_stats_levels(self):
        r = self.client.get(reverse("dashboard"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["total"], 3)
        self.assertNotIn("month", r.context)
        self.store.activate(PLAN_WEEKLY)
        r = self.client.get(reverse("dashboard"))
        self.assertEqual(r.context["month"], 3)
        self.assertEqual(r.context["revenue"], 200)
        self.assertNotIn("top_products", r.context)

    def test_monthly_full_stats_and_pages_render(self):
        self.store.plan = PLAN_MONTHLY
        self.store.plan_expires_at = timezone.now() + timedelta(days=5)
        self.store.save()
        r = self.client.get(reverse("dashboard"))
        self.assertEqual(r.context["top_products"][0]["n"], 6)
        for name in ("orders", "products", "store_settings", "plan", "blocked", "product_new"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def test_status_change_and_csv_formula_protection(self):
        self.store.activate(PLAN_WEEKLY)
        o = Order.objects.first()
        o.customer_name = "=HYPERLINK(\"http://x\")"
        o.save()
        self.client.post(reverse("order_status", args=[o.pk]), {"status": "shipping"})
        o.refresh_from_db()
        self.assertEqual(o.status, "shipping")
        self.client.post(reverse("order_status", args=[o.pk]), {"status": "hacked"})
        o.refresh_from_db()
        self.assertEqual(o.status, "shipping")
        body = self.client.get(reverse("orders_export")).content.decode("utf-8-sig")
        self.assertIn("'=HYPERLINK", body)

    def test_landing_and_login_pages(self):
        self.client.logout()
        for name in ("home", "signup", "login"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        r = self.client.post(reverse("login"), {"username": "a@test.com", "password": "Str0ng-pass-123"})
        self.assertRedirects(r, reverse("dashboard"))


# ---------------------------------------------------------------- images & sizes
import io  # noqa: E402

from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from PIL import Image  # noqa: E402

from .models import ProductImage  # noqa: E402


def png_file(name="a.png", size=(50, 40)):
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 30, 30)).save(buf, "PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


class ImageAndSizeTests(TestCase):
    def setUp(self):
        self.store, self.user = make_store()
        self.client.login(username="a@test.com", password="Str0ng-pass-123")

    def post_product(self, files=(), **extra):
        data = {"name": "قميص", "description": "", "price": 2000, "active": "on", **extra}
        if files:
            data["images"] = list(files)
        return self.client.post(reverse("product_new"), data)

    def test_upload_image_is_stored_and_served_as_jpeg(self):
        r = self.post_product([png_file()])
        self.assertRedirects(r, reverse("products"))
        img = ProductImage.objects.get()
        resp = self.client.get(reverse("product_image", args=[img.pk]))
        self.assertEqual(resp["Content-Type"], "image/jpeg")
        self.assertTrue(bytes(resp.content).startswith(b"\xff\xd8"))

    def test_free_plan_allows_one_image_only(self):
        r = self.post_product([png_file("1.png"), png_file("2.png")])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Product.objects.count(), 0)
        self.assertEqual(ProductImage.objects.count(), 0)

    def test_plan_limits(self):
        self.store.activate(PLAN_WEEKLY)
        self.assertEqual(self.post_product([png_file(f"{i}.png") for i in range(3)]).status_code, 302)
        self.assertEqual(self.post_product([png_file(f"{i}.png") for i in range(4)]).status_code, 200)
        self.store.activate(PLAN_MONTHLY)
        self.assertEqual(self.post_product([png_file(f"{i}.png") for i in range(8)]).status_code, 302)

    def test_non_image_rejected(self):
        bad = SimpleUploadedFile("x.png", b"<script>alert(1)</script>", content_type="image/png")
        r = self.post_product([bad])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Product.objects.count(), 0)

    def test_oversize_rejected(self):
        big = SimpleUploadedFile("x.png", b"0" * (8 * 1024 * 1024 + 1), content_type="image/png")
        self.assertEqual(self.post_product([big]).status_code, 200)
        self.assertEqual(Product.objects.count(), 0)

    def test_remove_image_and_isolation(self):
        self.post_product([png_file()])
        mine = ProductImage.objects.get()
        other, _ = make_store("b@test.com", "shop-b")
        p2 = Product.objects.create(store=other, name="x", price=100)
        foreign = ProductImage.objects.create(product=p2, data=b"x")
        self.client.post(reverse("product_edit", args=[mine.product_id]), {
            "name": "قميص", "price": 2000, "active": "on", "remove_images": [mine.pk, foreign.pk]})
        self.assertFalse(ProductImage.objects.filter(pk=mine.pk).exists())
        self.assertTrue(ProductImage.objects.filter(pk=foreign.pk).exists())

    def test_hidden_product_image_not_public(self):
        self.post_product([png_file()], **{})
        p = Product.objects.get()
        p.active = False
        p.save()
        img = ProductImage.objects.get()
        self.client.logout()
        self.assertEqual(self.client.get(reverse("product_image", args=[img.pk])).status_code, 404)

    def test_sizes_preset_and_extra(self):
        self.post_product(sizes_preset=["M", "S"], sizes_extra="42, 40")
        self.assertEqual(Product.objects.get().size_list, ["S", "M", "42", "40"])

    def test_bad_extra_size_rejected(self):
        r = self.post_product(sizes_extra="<b>")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Product.objects.count(), 0)

    def test_order_requires_valid_size(self):
        p = Product.objects.create(store=self.store, name="x", price=100, sizes="S,M")
        url = reverse("storefront_product", args=[self.store.slug, p.pk])
        self.client.logout()
        self.assertEqual(self.client.post(url, ORDER_DATA).status_code, 200)
        self.assertEqual(self.client.post(url, {**ORDER_DATA, "size": "XXL"}).status_code, 200)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(self.client.post(url, {**ORDER_DATA, "size": "M"}).status_code, 302)
        self.assertEqual(Order.objects.get().size, "M")

    def test_storefront_renders_gallery_and_sizes(self):
        self.store.activate(PLAN_WEEKLY)
        self.post_product([png_file("1.png"), png_file("2.png")], sizes_preset=["L"])
        p = Product.objects.get()
        self.client.logout()
        r = self.client.get(reverse("storefront_product", args=[self.store.slug, p.pk]))
        self.assertContains(r, "gthumb")
        self.assertContains(r, "المقاس")
        self.assertContains(self.client.get(reverse("storefront", args=[self.store.slug])), "/img/")


class DiscountAndFlowTests(TestCase):
    def setUp(self):
        self.store, self.user = make_store()
        self.client.login(username="a@test.com", password="Str0ng-pass-123")

    def test_discount_percent_and_validation(self):
        base = {"name": "x", "price": 3500, "active": "on"}
        self.assertEqual(self.client.post(reverse("product_new"), {**base, "old_price": 3000}).status_code, 200)
        self.assertEqual(Product.objects.count(), 0)
        self.client.post(reverse("product_new"), {**base, "old_price": 4200})
        p = Product.objects.get()
        self.assertEqual(p.discount_percent, 17)
        self.client.logout()
        self.assertContains(self.client.get(reverse("storefront", args=[self.store.slug])), "-17%")

    def test_status_buttons_flow(self):
        o = Order.objects.create(store=self.store, product_name="x", unit_price=100, quantity=1,
                                 customer_name="a", phone="0551234567", wilaya="w", commune="c")
        seen = []
        while o.next_step:
            seen.append(o.next_step[1])
            self.client.post(reverse("order_status", args=[o.pk]), {"status": o.next_step[0]})
            o.refresh_from_db()
        self.assertEqual(seen, ["قيد التأكيد", "قيد التوصيل", "تم التسليم"])
        self.assertEqual(o.status, "delivered")
        self.assertContains(self.client.get(reverse("orders")), "قيد التأكيد")


class AdminManualPlanTests(TestCase):
    def test_manual_paid_plan_without_date_gets_expiry(self):
        store, _ = make_store()
        admin_user = User.objects.create_superuser("admin", "x@x.com", "Adm1n-pass-123")
        self.client.login(username="admin", password="Adm1n-pass-123")
        r = self.client.post(reverse("admin:core_store_change", args=[store.pk]), {
            "owner": store.owner_id, "name": store.name, "slug": store.slug, "color": store.color,
            "plan": PLAN_MONTHLY, "plan_expires_at_0": "", "plan_expires_at_1": "", "weekly_used": "", "delivery_home": 0, "delivery_office": 0})
        store.refresh_from_db()
        self.assertEqual(store.plan, PLAN_MONTHLY, r.status_code)
        self.assertEqual(store.effective_plan, PLAN_MONTHLY)
        self.assertEqual(store.days_left, 30)


from .models import Category  # noqa: E402


class CategoryTests(TestCase):
    def setUp(self):
        self.store, self.user = make_store()
        self.client.login(username="a@test.com", password="Str0ng-pass-123")

    def test_create_duplicate_and_delete(self):
        self.client.post(reverse("categories"), {"name": "أحذية"})
        self.client.post(reverse("categories"), {"name": "أحذية"})
        self.assertEqual(Category.objects.count(), 1)
        p = Product.objects.create(store=self.store, name="x", price=100, category=Category.objects.get())
        self.client.post(reverse("category_delete", args=[Category.objects.get().pk]))
        p.refresh_from_db()
        self.assertIsNone(p.category)

    def test_cannot_use_other_stores_category(self):
        other, _ = make_store("b@test.com", "shop-b")
        foreign = Category.objects.create(store=other, name="سراويل")
        r = self.client.post(reverse("product_new"), {"name": "x", "price": 100, "active": "on", "category": foreign.pk})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Product.objects.count(), 0)
        self.client.post(reverse("category_delete", args=[foreign.pk]))
        self.assertTrue(Category.objects.filter(pk=foreign.pk).exists())

    def test_storefront_filters_by_category(self):
        shoes = Category.objects.create(store=self.store, name="أحذية")
        pants = Category.objects.create(store=self.store, name="سراويل")
        Product.objects.create(store=self.store, name="حذاء-رياضي", price=100, category=shoes)
        Product.objects.create(store=self.store, name="سروال-جينز", price=100, category=pants)
        self.client.logout()
        url = reverse("storefront", args=[self.store.slug])
        r = self.client.get(url + f"?c={shoes.pk}")
        self.assertContains(r, "حذاء-رياضي")
        self.assertNotContains(r, "سروال-جينز")
        self.assertContains(self.client.get(url), "سروال-جينز")
        self.assertContains(self.client.get(url + "?c=abc"), "حذاء-رياضي")


class ProductColorTests(TestCase):
    def setUp(self):
        self.store, self.user = make_store()
        self.client.login(username="a@test.com", password="Str0ng-pass-123")

    def test_colors_saved_preset_and_extra(self):
        self.client.post(reverse("product_new"), {
            "name": "سروال", "price": 3000, "active": "on",
            "colors_preset": ["أزرق", "أسود"], "colors_extra": "فستقي, نبيتي"})
        p = Product.objects.get()
        self.assertEqual([c["name"] for c in p.color_list], ["أسود", "أزرق", "فستقي", "نبيتي"])
        self.assertEqual(p.color_list[0]["hex"], "#111827")
        self.assertEqual(p.color_list[2]["hex"], "")

    def test_bad_color_rejected(self):
        r = self.client.post(reverse("product_new"), {"name": "x", "price": 100, "active": "on", "colors_extra": "<b>"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Product.objects.count(), 0)

    def test_order_requires_valid_color(self):
        p = Product.objects.create(store=self.store, name="x", price=100, colors="أسود,أزرق")
        url = reverse("storefront_product", args=[self.store.slug, p.pk])
        self.client.logout()
        self.assertEqual(self.client.post(url, ORDER_DATA).status_code, 200)
        self.assertEqual(self.client.post(url, {**ORDER_DATA, "color": "أحمر"}).status_code, 200)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(self.client.post(url, {**ORDER_DATA, "color": "أزرق"}).status_code, 302)
        self.assertEqual(Order.objects.get().color, "أزرق")
        self.assertContains(self.client.get(url), "sw-opt")


class DinarPriceTests(TestCase):
    def test_plans_show_dinars_only(self):
        html = self.client.get("/").content.decode()
        self.assertIn("250 دج", html)
        self.assertIn("1250 دج", html)
        self.assertNotIn("$", html.split("<body")[1].split("<script")[0].replace("${", ""))


from .models import PLAN_MONTHLY_LITE, PLAN_WEEKLY_PLUS, PLANS  # noqa: E402


class MorePlansTests(TestCase):
    def setUp(self):
        self.store, self.user = make_store()

    def test_prices_in_dinars(self):
        self.assertEqual([p["dzd"] for p in PLANS.values()], [0, 250, 350, 600, 1250])

    def test_weekly_plus_not_once_only_and_limits(self):
        self.store.activate(PLAN_WEEKLY_PLUS)
        self.assertEqual(self.store.rules["max_products"], 60)
        self.assertEqual(self.store.days_left, 7)
        self.store.activate(PLAN_WEEKLY_PLUS)  # renewing is allowed
        self.assertEqual(self.store.days_left, 14)

    def test_upgrade_starts_now_and_downgrade_refused(self):
        self.store.activate(PLAN_MONTHLY_LITE)
        self.store.activate(PLAN_MONTHLY)
        self.assertEqual(self.store.effective_plan, PLAN_MONTHLY)
        self.assertEqual(self.store.days_left, 30)
        with self.assertRaises(ValueError):
            self.store.activate(PLAN_MONTHLY_LITE)
        with self.assertRaises(ValueError):
            self.store.activate(PLAN_WEEKLY_PLUS)

    def test_vance_mark_shown_even_on_monthly(self):
        self.store.activate(PLAN_MONTHLY)
        r = self.client.get(reverse("storefront", args=[self.store.slug]))
        self.assertContains(r, "مدعوم من")

    def test_landing_and_plan_page_list_all_plans(self):
        html = self.client.get("/").content.decode()
        for price in ("350 دج", "600 دج", "250 دج", "1250 دج"):
            self.assertIn(price, html)
        self.client.login(username="a@test.com", password="Str0ng-pass-123")
        self.assertContains(self.client.get(reverse("plan")), "الشهرية الأساسية")
        self.assertContains(self.client.get(reverse("plan")), "instagram.com/vance.b2027")


class DeliveryTests(TestCase):
    def setUp(self):
        self.store, self.user = make_store(slug="dl")
        self.p = Product.objects.create(store=self.store, name="حذاء", price=2000)
        self.url = reverse("storefront_product", args=[self.store.slug, self.p.pk])
        self.client.login(username="a@test.com", password="Str0ng-pass-123")
        self.client.post(reverse("delivery"), {
            "delivery_home": "600", "delivery_office": "400", "free_delivery_over": "5000",
            "home_19": "700", "office_19": ""})
        self.client.logout()

    def test_settings_saved_and_table(self):
        self.store.refresh_from_db()
        t = self.store.delivery_table()
        self.assertEqual(t["19 - سطيف"], (700, 400))   # override home, default office
        self.assertEqual(t["16 - الجزائر"], (600, 400))

    def test_order_uses_wilaya_price_and_type(self):
        self.client.post(self.url, ORDER_DATA)
        self.assertEqual(Order.objects.get().delivery_price, 700)
        Order.objects.all().delete()
        self.client.post(self.url, {**ORDER_DATA, "delivery_type": "office"})
        o = Order.objects.get()
        self.assertEqual((o.delivery_price, o.total), (400, 2400))

    def test_free_over_threshold_ignores_client(self):
        self.client.post(self.url, {**ORDER_DATA, "quantity": 3, "delivery_price": "1"})  # 6000 >= 5000
        o = Order.objects.get()
        self.assertEqual((o.delivery_price, o.total), (0, 6000))

    def test_bad_delivery_type_rejected(self):
        r = self.client.post(self.url, {**ORDER_DATA, "delivery_type": "drone"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Order.objects.count(), 0)

    def test_invalid_price_rejected_and_login_required(self):
        self.client.login(username="a@test.com", password="Str0ng-pass-123")
        self.client.post(reverse("delivery"), {"delivery_home": "abc"})
        self.store.refresh_from_db()
        self.assertEqual(self.store.delivery_home, 600)
        self.client.logout()
        self.assertEqual(self.client.get(reverse("delivery")).status_code, 302)

    def test_other_store_untouched(self):
        other, _ = make_store(email="b@test.com", slug="dl2")
        self.assertEqual(other.delivery_home, 0)
        self.assertEqual(other.delivery_table()["19 - سطيف"], (0, 0))


import io  # noqa: E402

from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from PIL import Image  # noqa: E402


def png_file(name="x.png", size=(50, 30)):
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 30, 30)).save(buf, "PNG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/png")


class StockTests(TestCase):
    def setUp(self):
        self.store, self.user = make_store(slug="stk")
        self.p = Product.objects.create(store=self.store, name="قميص", price=1000, stock=3)
        self.url = reverse("storefront_product", args=[self.store.slug, self.p.pk])

    def test_order_decrements_stock(self):
        self.client.post(self.url, {**ORDER_DATA, "quantity": 2})
        self.p.refresh_from_db()
        self.assertEqual(self.p.stock, 1)

    def test_cannot_order_more_than_stock_or_when_sold_out(self):
        r = self.client.post(self.url, {**ORDER_DATA, "quantity": 4})
        self.assertEqual((r.status_code, Order.objects.count()), (200, 0))
        self.client.post(self.url, {**ORDER_DATA, "quantity": 3})
        self.p.refresh_from_db()
        self.assertEqual(self.p.stock, 0)
        r = self.client.post(self.url, {**ORDER_DATA, "phone": "0661234567"})
        self.assertEqual(Order.objects.count(), 1)
        self.assertContains(self.client.get(self.url), "نفد المخزون")

    def test_unlimited_when_blank(self):
        self.p.stock = None
        self.p.save()
        self.client.post(self.url, {**ORDER_DATA, "quantity": 9})
        self.assertEqual(Order.objects.count(), 1)

    def test_cancel_restores_stock_and_reopen_takes_again(self):
        self.client.post(self.url, {**ORDER_DATA, "quantity": 2})
        o = Order.objects.get()
        self.client.login(username="a@test.com", password="Str0ng-pass-123")
        self.client.post(reverse("order_status", args=[o.pk]), {"status": "cancelled"})
        self.p.refresh_from_db()
        self.assertEqual(self.p.stock, 3)
        self.client.post(reverse("order_status", args=[o.pk]), {"status": "cancelled"})  # again: no double add
        self.p.refresh_from_db()
        self.assertEqual(self.p.stock, 3)
        self.client.post(reverse("order_status", args=[o.pk]), {"status": "new"})
        self.p.refresh_from_db()
        self.assertEqual(self.p.stock, 1)


class MediaAndPhoneTests(TestCase):
    def setUp(self):
        self.store, self.user = make_store(slug="med")
        self.client.login(username="a@test.com", password="Str0ng-pass-123")

    def post(self, **extra):
        return self.client.post(reverse("store_settings"), {"name": "N", "color": self.store.color, **extra})

    def test_logo_cover_and_phone(self):
        r = self.post(phone="0551 23 45 67", logo=png_file(), cover=png_file(size=(2000, 600)))
        self.assertRedirects(r, reverse("store_settings"))
        self.store.refresh_from_db()
        self.assertEqual((self.store.phone, self.store.has_logo, self.store.has_cover), ("0551234567", True, True))
        self.client.logout()
        self.assertEqual(self.client.get(reverse("store_logo", args=["med"])).status_code, 200)
        self.assertEqual(self.client.get(reverse("store_cover", args=["med"])).status_code, 200)
        page = self.client.get(reverse("storefront", args=["med"]))
        self.assertContains(page, "wa.me/213551234567")

    def test_bad_phone_and_fake_image_rejected(self):
        self.assertEqual(self.post(phone="123").status_code, 200)
        fake = SimpleUploadedFile("a.png", b"<script>alert(1)</script>", content_type="image/png")
        self.assertEqual(self.post(phone="", logo=fake).status_code, 200)
        self.store.refresh_from_db()
        self.assertFalse(self.store.has_logo)

    def test_remove_logo_and_no_logo_404(self):
        self.post(phone="", logo=png_file())
        self.post(phone="", remove_logo="on")
        self.store.refresh_from_db()
        self.assertFalse(self.store.has_logo)
        self.assertEqual(self.client.get(reverse("store_logo", args=["med"])).status_code, 404)


class StatsTests(TestCase):
    def test_dashboard_with_stats_and_low_stock(self):
        store, user = make_store(slug="sts")
        store.plan = PLAN_MONTHLY
        store.plan_expires_at = timezone.now() + timedelta(days=5)
        store.save()
        p = Product.objects.create(store=store, name="ص", price=500, stock=2)
        Order.objects.create(store=store, product=p, product_name="ص", unit_price=500, quantity=2,
                             customer_name="a", phone="0551234567", wilaya="19 - سطيف", commune="x",
                             status=Order.DELIVERED, delivery_price=300)
        self.client.login(username="a@test.com", password="Str0ng-pass-123")
        r = self.client.get(reverse("dashboard"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["avg_order"], 1300)
        self.assertEqual(r.context["rate_delivered"], 100)
        self.assertEqual(sum(d["n"] for d in r.context["week"]), 1)
        self.assertEqual(len(r.context["low_stock"]), 1)


class CouponTests(TestCase):
    def setUp(self):
        from .models import Coupon
        self.Coupon = Coupon
        self.store, self.user = make_store(slug="cpn")
        self.p = Product.objects.create(store=self.store, name="سروال", price=2000)
        self.url = reverse("storefront_product", args=[self.store.slug, self.p.pk])
        self.c = Coupon.objects.create(store=self.store, code="RAM10", kind="percent", value=10, max_uses=1)

    def order(self, code, **kw):
        return self.client.post(self.url, {**ORDER_DATA, "coupon": code, **kw})

    def test_percent_discount_applied_and_counted(self):
        self.order("ram10", quantity=2)  # lower case accepted; 4000 -> -400
        o = Order.objects.get()
        self.assertEqual((o.discount, o.coupon_code, o.total), (400, "RAM10", 3600))
        self.c.refresh_from_db()
        self.assertEqual(self.c.uses, 1)

    def test_max_uses_and_invalid_and_inactive(self):
        self.order("RAM10")
        r = self.order("RAM10", phone="0661234567")
        self.assertEqual(Order.objects.count(), 1)
        self.assertContains(r, "غير صالح")
        r = self.order("NOPE", phone="0771234567")
        self.assertEqual(Order.objects.count(), 1)
        self.c.uses, self.c.active = 0, False
        self.c.save()
        self.order("RAM10", phone="0771234568")
        self.assertEqual(Order.objects.count(), 1)

    def test_fixed_discount_never_exceeds_price(self):
        self.c.kind, self.c.value, self.c.max_uses = "fixed", 5000, None
        self.c.save()
        self.order("RAM10")
        o = Order.objects.get()
        self.assertEqual((o.discount, o.total), (2000, 0))

    def test_coupon_of_other_store_rejected(self):
        other, _ = make_store(email="b@test.com", slug="cpn2")
        self.Coupon.objects.create(store=other, code="OTHER", kind="percent", value=50)
        self.order("OTHER")
        self.assertEqual(Order.objects.count(), 0)

    def test_preview_endpoint(self):
        u = reverse("coupon_check", args=["cpn"])
        j = self.client.get(u, {"code": "ram10", "p": self.p.pk, "q": 1}).json()
        self.assertEqual((j["ok"], j["discount"]), (True, 200))
        self.assertFalse(self.client.get(u, {"code": "x", "p": self.p.pk}).json()["ok"])

    def test_dashboard_create_toggle_delete_and_isolation(self):
        self.client.login(username="a@test.com", password="Str0ng-pass-123")
        r = self.client.post(reverse("coupons"), {"code": "eid20", "kind": "percent", "value": 20})
        self.assertRedirects(r, reverse("coupons"))
        c = self.Coupon.objects.get(code="EID20")
        self.assertEqual(self.client.post(reverse("coupons"), {"code": "EID20", "kind": "percent", "value": 5}).status_code, 200)
        self.assertEqual(self.client.post(reverse("coupons"), {"code": "BIG", "kind": "percent", "value": 95}).status_code, 200)
        self.client.post(reverse("coupon_toggle", args=[c.pk]))
        c.refresh_from_db()
        self.assertFalse(c.active)
        other, _ = make_store(email="b@test.com", slug="cpn3")
        oc = self.Coupon.objects.create(store=other, code="ZZZ", kind="fixed", value=10)
        self.assertEqual(self.client.post(reverse("coupon_delete", args=[oc.pk])).status_code, 404)
        self.client.post(reverse("coupon_delete", args=[c.pk]))
        self.assertFalse(self.Coupon.objects.filter(pk=c.pk).exists())


class SeoTests(TestCase):
    def setUp(self):
        self.store, self.user = make_store(slug="seo")
        self.p = Product.objects.create(store=self.store, name="حذاء رياضي", price=2500, description="حذاء مريح للجري")
        Product.objects.create(store=self.store, name="مخفي", price=100, active=False)

    def test_robots_and_sitemap(self):
        r = self.client.get("/robots.txt")
        self.assertEqual(r.status_code, 200)
        t = r.content.decode()
        self.assertIn("Disallow: /dashboard/", t)
        self.assertIn("Sitemap: http://testserver/sitemap.xml", t)
        self.assertNotIn("Disallow: /\n", t)
        x = self.client.get("/sitemap.xml").content.decode()
        self.assertIn("<loc>http://testserver/</loc>", x)
        self.assertIn("/s/seo/", x)
        self.assertIn(f"/s/seo/p/{self.p.pk}/", x)
        self.assertEqual(x.count("/p/"), 1)            # the hidden product is not listed
        import xml.dom.minidom
        xml.dom.minidom.parseString(x.encode())        # well-formed

    def test_home_meta_and_schema(self):
        h = self.client.get("/").content.decode()
        for needle in ('<link rel="canonical" href="http://testserver/">', 'property="og:title"', 'name="description"',
                       "application/ld+json", '"@type": "Organization"', '"@type": "FAQPage"', "index,follow"):
            self.assertIn(needle, h)
        self.assertEqual(h.count("<h1"), 1)
        self.assertNotIn("noindex", h)

    def test_product_page_schema_and_canonical_without_query(self):
        h = self.client.get(f"/s/seo/p/{self.p.pk}/?utm=x").content.decode()
        self.assertIn(f'<link rel="canonical" href="http://testserver/s/seo/p/{self.p.pk}/">', h)
        self.assertIn('"@type": "Product"', h)
        self.assertIn('"price": "2500"', h)
        self.assertIn('"priceCurrency": "DZD"', h)
        self.assertIn("InStock", h)

    def test_store_page_and_empty_store_noindex(self):
        h = self.client.get("/s/seo/?c=1").content.decode()
        self.assertIn('<link rel="canonical" href="http://testserver/s/seo/">', h)
        self.assertIn("OnlineStore", h)
        other, _ = make_store(email="e@test.com", slug="empty")
        self.assertIn('content="noindex,follow"', self.client.get("/s/empty/").content.decode())

    def test_private_pages_are_noindex(self):
        self.assertIn("noindex", self.client.get("/login/").content.decode())
        r = self.client.get("/login/")
        self.assertIn("noindex", r["X-Robots-Tag"])
        self.client.login(username="a@test.com", password="Str0ng-pass-123")
        r = self.client.get("/dashboard/")
        self.assertIn("noindex", r.content.decode())
        self.assertIn("noindex", r["X-Robots-Tag"])
        self.assertIn("noindex", self.client.get("/s/seo/thanks/").content.decode())

    def test_json_ld_is_escaped(self):
        self.p.name = "</script><b>x"
        self.p.save()
        h = self.client.get(f"/s/seo/p/{self.p.pk}/").content.decode()
        self.assertNotIn("</script><b>", h)

    def test_all_internal_links_on_home_work(self):
        import re
        h = self.client.get("/").content.decode()
        for href in set(re.findall(r'href="(/[^"#]*)"', h)):
            if href.startswith("/static/"):
                continue
            self.assertIn(self.client.get(href).status_code, (200, 302), href)


class GoogleVerifyFileTests(TestCase):
    def test_file_served_exactly(self):
        r = self.client.get("/googleec2bfa3f0f2179d7.html")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.content.decode(), "google-site-verification: googleec2bfa3f0f2179d7.html")


class QuantityOfferTests(TestCase):
    def setUp(self):
        self.store, self.user = make_store(slug="qo")
        self.p = Product.objects.create(store=self.store, name="قميص", price=2500)
        self.url = reverse("storefront_product", args=[self.store.slug, self.p.pk])
        self.client.login(username="a@test.com", password="Str0ng-pass-123")

    def save_offers(self, **extra):
        data = {"name": "قميص", "price": 2500, "active": "on", **extra}
        return self.client.post(reverse("product_edit", args=[self.p.pk]), data)

    def test_save_and_price_tiers(self):
        r = self.save_offers(offer1_qty=2, offer1_price=2300, offer2_qty=3, offer2_price=2000)
        self.assertRedirects(r, reverse("products"))
        self.p.refresh_from_db()
        self.assertEqual([self.p.unit_price_for(q) for q in (1, 2, 3, 5)], [2500, 2300, 2000, 2000])

    def test_validation(self):
        for bad in ({"offer1_qty": 2},                                   # price missing
                    {"offer1_qty": 2, "offer1_price": 2600},             # not cheaper
                    {"offer1_qty": 2, "offer1_price": 2000, "offer2_qty": 3, "offer2_price": 2100},  # not decreasing
                    {"offer1_qty": 2, "offer1_price": 2000, "offer2_qty": 2, "offer2_price": 1900}):  # duplicate qty
            self.assertEqual(self.save_offers(**bad).status_code, 200, bad)
        self.assertEqual(self.p.quantity_offers.count(), 0)

    def test_clearing_removes_offers_and_optional(self):
        self.save_offers(offer1_qty=2, offer1_price=2300)
        self.assertEqual(self.p.quantity_offers.count(), 1)
        self.save_offers()
        self.assertEqual(self.p.quantity_offers.count(), 0)

    def test_order_uses_offer_price_server_side(self):
        self.save_offers(offer1_qty=2, offer1_price=2300)
        self.client.logout()
        self.client.post(self.url, {**ORDER_DATA, "quantity": 1})
        self.assertEqual(Order.objects.get().unit_price, 2500)
        Order.objects.all().delete()
        self.client.post(self.url, {**ORDER_DATA, "quantity": 2, "unit_price": "1"})
        o = Order.objects.get()
        self.assertEqual((o.unit_price, o.subtotal), (2300, 4600))

    def test_page_shows_offers(self):
        self.save_offers(offer1_qty=2, offer1_price=2300)
        self.client.logout()
        r = self.client.get(self.url)
        self.assertContains(r, "اختر العرض")
        self.assertContains(r, "أفضل عرض")
        self.assertContains(r, "<bdi>4600</bdi>")  # 2 pieces x 2300
        self.assertContains(r, "<bdi>5000</bdi>")  # crossed-out normal price

    def test_no_offers_keeps_old_behaviour(self):
        self.client.logout()
        self.client.post(self.url, {**ORDER_DATA, "quantity": 3})
        self.assertEqual(Order.objects.get().subtotal, 7500)


class FreeDeliveryQtyTests(TestCase):
    def setUp(self):
        self.store, self.user = make_store(slug="fdq")
        self.store.delivery_home = 600
        self.store.save()
        self.p = Product.objects.create(store=self.store, name="قميص", price=1000, free_delivery_qty=3)
        self.url = reverse("storefront_product", args=[self.store.slug, self.p.pk])

    def test_free_from_three_pieces_only(self):
        self.client.post(self.url, {**ORDER_DATA, "quantity": 2})
        self.assertEqual(Order.objects.get().delivery_price, 600)
        Order.objects.all().delete()
        self.client.post(self.url, {**ORDER_DATA, "quantity": 3})
        o = Order.objects.get()
        self.assertEqual((o.delivery_price, o.total), (0, 3000))

    def test_disabled_by_default_and_form_validation(self):
        self.p.free_delivery_qty = None
        self.p.save()
        self.client.post(self.url, {**ORDER_DATA, "quantity": 5})
        self.assertEqual(Order.objects.get().delivery_price, 600)
        self.client.login(username="a@test.com", password="Str0ng-pass-123")
        r = self.client.post(reverse("product_edit", args=[self.p.pk]),
                             {"name": "x", "price": 1000, "active": "on", "free_delivery_qty": 1})
        self.assertEqual(r.status_code, 200)
        r = self.client.post(reverse("product_edit", args=[self.p.pk]),
                             {"name": "x", "price": 1000, "active": "on", "free_delivery_qty": 4})
        self.assertRedirects(r, reverse("products"))
        self.p.refresh_from_db()
        self.assertEqual(self.p.free_delivery_qty, 4)

    def test_page_mentions_offer(self):
        self.assertContains(self.client.get(self.url), "توصيل مجاني")


class BuyersCountTests(TestCase):
    def setUp(self):
        self.store, self.user = make_store(slug="byr")
        self.p = Product.objects.create(store=self.store, name="حذاء", price=1000)
        self.url = reverse("storefront_product", args=[self.store.slug, self.p.pk])
        for i, st in enumerate(["new", "delivered", "cancelled", "returned", "shipping"]):
            Order.objects.create(store=self.store, product=self.p, product_name="حذاء", unit_price=1000, quantity=1,
                                 customer_name="x", phone=f"055123456{i}", wilaya="19 - سطيف", commune="c", status=st)

    def test_hidden_by_default(self):
        self.assertNotContains(self.client.get(self.url), "اشترى هذا المنتج")
        self.assertNotContains(self.client.get(f"/s/{self.store.slug}/"), "اشتروه")

    def test_real_count_when_enabled_excludes_cancelled_and_returned(self):
        self.store.show_buyers = True
        self.store.save()
        self.assertContains(self.client.get(self.url), "اشترى هذا المنتج 3 أشخاص")
        self.assertContains(self.client.get(f"/s/{self.store.slug}/"), "3 اشتروه")

    def test_texts_and_zero(self):
        self.store.show_buyers = True
        self.store.save()
        Order.objects.all().delete()
        self.assertNotContains(self.client.get(self.url), "اشترى هذا المنتج")
        self.assertEqual(self.p.buyers_text, "")
        for n, txt in ((1, "شخص واحد"), (2, "شخصان"), (11, "11 شخصاً")):
            Order.objects.all().delete()
            for i in range(n):
                Order.objects.create(store=self.store, product=self.p, product_name="x", unit_price=1, quantity=1,
                                     customer_name="x", phone=f"05512345{i:02d}", wilaya="19 - سطيف", commune="c")
            self.assertIn(txt, Product.objects.get(pk=self.p.pk).buyers_text)

    def test_owner_toggles_in_settings(self):
        self.client.login(username="a@test.com", password="Str0ng-pass-123")
        self.client.post(reverse("store_settings"), {"name": "N", "color": self.store.color, "phone": "", "show_buyers": "on"})
        self.store.refresh_from_db()
        self.assertTrue(self.store.show_buyers)


class LoginLimitAndLegalTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        User = get_user_model()
        User.objects.create_user(username="a@b.com", email="a@b.com", password="Correct-pass-123")

    def test_lock_after_five_failures(self):
        url = reverse("login")
        for _ in range(5):
            r = self.client.post(url, {"username": "a@b.com", "password": "bad"})
            self.assertEqual(r.status_code, 200)
        r = self.client.post(url, {"username": "a@b.com", "password": "Correct-pass-123"})
        self.assertEqual(r.status_code, 429)
        self.assertContains(r, "محاولات كثيرة", status_code=429)

    def test_login_still_works(self):
        r = self.client.post(reverse("login"), {"username": "a@b.com", "password": "Correct-pass-123"})
        self.assertEqual(r.status_code, 302)

    def test_legal_pages(self):
        self.assertContains(self.client.get(reverse("terms")), "شروط الاستخدام")
        self.assertContains(self.client.get(reverse("privacy")), "سياسة الخصوصية")
        self.assertContains(self.client.get("/sitemap.xml"), "/terms/")


class PasswordResetTests(TestCase):
    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        get_user_model().objects.create_user(username="r@b.com", email="r@b.com", password="Old-pass-12345")

    def test_disabled_without_email_settings(self):
        with self.settings(EMAIL_ENABLED=False):
            self.assertEqual(self.client.get(reverse("password_reset")).status_code, 404)
            self.assertNotContains(self.client.get(reverse("login")), "نسيت كلمة المرور")

    def test_full_flow(self):
        import re
        from django.core import mail
        with self.settings(EMAIL_ENABLED=True, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
            self.assertContains(self.client.get(reverse("login")), "نسيت كلمة المرور")
            r = self.client.post(reverse("password_reset"), {"email": "r@b.com"})
            self.assertRedirects(r, reverse("password_reset_done"))
            self.assertEqual(len(mail.outbox), 1)
            link = re.search(r"https?://\S+/password-reset/\S+", mail.outbox[0].body).group(0)
            path = "/" + link.split("/", 3)[3]
            r = self.client.get(path, follow=True)
            r = self.client.post(r.request["PATH_INFO"], {"new_password1": "New-pass-98765x", "new_password2": "New-pass-98765x"})
            self.assertRedirects(r, reverse("password_reset_complete"))
            self.assertTrue(self.client.login(username="r@b.com", password="New-pass-98765x"))

    def test_unknown_email_sends_nothing(self):
        from django.core import mail
        with self.settings(EMAIL_ENABLED=True, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
            self.client.post(reverse("password_reset"), {"email": "no@b.com"})
            self.assertEqual(len(mail.outbox), 0)
