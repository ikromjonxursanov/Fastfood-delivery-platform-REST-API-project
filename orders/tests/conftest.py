"""Fixtures shared by the order tests."""

import pytest

from menu.factories import MenuItemFactory
from orders import services
from orders.models import Order


@pytest.fixture
def place_order():
    """Create an order through the real service path.

    Tests use this rather than a factory whenever they care about the *effects*
    of checkout - stock reservation, snapshots, history - because those are
    produced by the service, not by the model.
    """

    def _place(user, menu_item, quantity=2, **kwargs):
        return services.create_order(
            user=user,
            phone_number="+998901234567",
            delivery_address="Tashkent, Amir Temur 15",
            items=[{"menu_item_id": menu_item.pk, "quantity": quantity}],
            **kwargs,
        )

    return _place


@pytest.fixture
def order(customer, menu_item, place_order):
    return place_order(customer, menu_item, quantity=2)


@pytest.fixture
def second_item(category):
    return MenuItemFactory(
        category=category, name="Fries", price="12000.00", stock=20, preparation_time=5
    )


@pytest.fixture
def advance_to():
    """Drive an order to a given status through the normal transition path."""
    sequence = [
        Order.Status.CONFIRMED,
        Order.Status.PREPARING,
        Order.Status.ON_THE_WAY,
        Order.Status.DELIVERED,
    ]

    def _advance(order, target, actor=None):
        for status in sequence:
            services.transition_order(order_id=order.pk, new_status=status, actor=actor)
            if status == target:
                break
        order.refresh_from_db()
        return order

    return _advance
