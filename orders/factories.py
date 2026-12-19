"""Test object factories for orders.

``OrderFactory`` builds a *raw* order row; it deliberately does not reserve
stock or write history, because tests that care about those effects must go
through ``orders.services.create_order`` - the real path.
"""

from decimal import Decimal

import factory
from django.utils import timezone

from users.factories import UserFactory

from .models import Order, OrderItem, PromoCode


class OrderFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Order

    user = factory.SubFactory(UserFactory)
    phone_number = "+998901234567"
    delivery_address = "Tashkent, Amir Temur 15"
    status = Order.Status.PENDING
    subtotal_amount = Decimal("0.00")
    discount_amount = Decimal("0.00")
    delivery_fee = Decimal("0.00")
    total_price = Decimal("0.00")


class OrderItemFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = OrderItem

    order = factory.SubFactory(OrderFactory)
    quantity = 1
    unit_price = Decimal("25000.00")
    item_name = factory.LazyAttribute(
        lambda obj: obj.menu_item.name if obj.menu_item else "Deleted dish"
    )
    subtotal = factory.LazyAttribute(lambda obj: obj.unit_price * obj.quantity)
    reserved_quantity = factory.LazyAttribute(lambda obj: obj.quantity)


class PromoCodeFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = PromoCode

    code = factory.Sequence(lambda n: f"PROMO{n}")
    discount_type = PromoCode.DiscountType.PERCENT
    value = Decimal("10.00")
    min_order_amount = Decimal("0.00")
    valid_from = factory.LazyFunction(timezone.now)
    per_user_limit = 1
    is_active = True
