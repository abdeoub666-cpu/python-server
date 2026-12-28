from django.contrib.auth import views as auth_views
from django.urls import path

from . import seo, views
from .forms import LoginForm

urlpatterns = [
    path("", views.home, name="home"),
    path("robots.txt", seo.robots_txt, name="robots"),
    path("googleec2bfa3f0f2179d7.html", seo.google_verification_file, name="google_verify"),
    path("sitemap.xml", seo.sitemap_xml, name="sitemap"),
    path("signup/", views.signup, name="signup"),
    path("login/", auth_views.LoginView.as_view(template_name="auth_login.html", authentication_form=LoginForm,
                                                 redirect_authenticated_user=True), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),

    path("dashboard/", views.dashboard, name="dashboard"),
    path("dashboard/orders/", views.orders, name="orders"),
    path("dashboard/orders/export/", views.orders_export, name="orders_export"),
    path("dashboard/orders/<int:pk>/status/", views.order_status, name="order_status"),
    path("dashboard/products/", views.products, name="products"),
    path("dashboard/products/new/", views.product_new, name="product_new"),
    path("dashboard/products/<int:pk>/edit/", views.product_edit, name="product_edit"),
    path("dashboard/products/<int:pk>/delete/", views.product_delete, name="product_delete"),
    path("dashboard/delivery/", views.delivery, name="delivery"),
    path("dashboard/settings/", views.store_settings, name="store_settings"),
    path("dashboard/plan/", views.plan_page, name="plan"),
    path("dashboard/categories/", views.categories, name="categories"),
    path("dashboard/categories/<int:pk>/delete/", views.category_delete, name="category_delete"),
    path("dashboard/blocked/", views.blocked, name="blocked"),
    path("dashboard/coupons/", views.coupons, name="coupons"),
    path("dashboard/coupons/<int:pk>/toggle/", views.coupon_toggle, name="coupon_toggle"),
    path("dashboard/coupons/<int:pk>/delete/", views.coupon_delete, name="coupon_delete"),
    path("dashboard/blocked/<int:pk>/delete/", views.blocked_delete, name="blocked_delete"),

    path("s/<slug:slug>/", views.storefront, name="storefront"),
    path("s/<slug:slug>/p/<int:pk>/", views.storefront_product, name="storefront_product"),
    path("logo/<slug:slug>/", views.store_logo, name="store_logo"),
    path("cover/<slug:slug>/", views.store_cover, name="store_cover"),
    path("img/<int:pk>/", views.product_image, name="product_image"),
    path("s/<slug:slug>/coupon/", views.coupon_check, name="coupon_check"),
    path("s/<slug:slug>/thanks/", views.storefront_thanks, name="storefront_thanks"),
]
