from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import OrderViewSet, PromoValidateView

app_name = "orders"

router = DefaultRouter()
router.register("", OrderViewSet, basename="order")

urlpatterns = [
    # Declared before the router so the literal path is not swallowed by the
    # viewset's UUID detail route.
    path("promo/validate/", PromoValidateView.as_view(), name="promo-validate"),
    *router.urls,
]
