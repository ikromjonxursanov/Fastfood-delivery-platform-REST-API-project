"""Populate a development database with a realistic menu and promo codes."""

from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from menu.models import Category, MenuItem, Tag
from orders.models import PromoCode

TAGS = ["spicy", "vegan", "new", "bestseller"]

MENU = {
    "Burgers": (
        1,
        [
            ("Cheeseburger", "Beef patty, cheddar, pickles", "35000.00", 10, ["bestseller"]),
            ("Chicken burger", "Crispy chicken fillet", "30000.00", 12, []),
            ("Double beef", "Two beef patties", "52000.00", 10, ["bestseller"]),
            ("Spicy chicken", "Chilli mayo and jalapenos", "38000.00", 12, ["spicy", "new"]),
        ],
    ),
    "Pizza": (
        2,
        [
            ("Pepperoni", "Pepperoni and mozzarella", "75000.00", 20, ["bestseller"]),
            ("Four cheese", "Mozzarella, cheddar, parmesan, blue cheese", "82000.00", 18, []),
            ("Veggie", "Peppers, olives, mushrooms", "68000.00", 18, ["vegan"]),
        ],
    ),
    "Sides": (
        3,
        [
            ("French fries", "Salted, with ketchup", "15000.00", 5, ["vegan"]),
            ("Onion rings", "Crispy battered rings", "18000.00", 6, ["vegan"]),
        ],
    ),
    "Drinks": (
        4,
        [
            ("Cola 0.5", "Chilled", "10000.00", 1, []),
            ("Fresh orange juice", "Squeezed to order", "22000.00", 4, ["vegan", "new"]),
        ],
    ),
}

PROMOS = [
    {
        "code": "WELCOME10",
        "description": "10% off your first order",
        "discount_type": PromoCode.DiscountType.PERCENT,
        "value": Decimal("10.00"),
        "max_discount_amount": Decimal("20000.00"),
        "per_user_limit": 1,
    },
    {
        "code": "FREEFRIES",
        "description": "15 000 off orders above 100 000",
        "discount_type": PromoCode.DiscountType.FIXED,
        "value": Decimal("15000.00"),
        "min_order_amount": Decimal("100000.00"),
        "per_user_limit": 3,
    },
]


class Command(BaseCommand):
    help = "Populate the menu with demo categories, dishes, tags and promo codes."

    def add_arguments(self, parser):
        parser.add_argument(
            "--stock",
            type=int,
            default=50,
            help="Portions to stock for every newly created dish.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        tags = {name: Tag.objects.get_or_create(name=name)[0] for name in TAGS}
        created_items = 0

        for category_name, (order, dishes) in MENU.items():
            category, _ = Category.objects.get_or_create(
                name=category_name, defaults={"display_order": order}
            )
            for name, description, price, prep_time, dish_tags in dishes:
                item, is_new = MenuItem.objects.get_or_create(
                    category=category,
                    name=name,
                    defaults={
                        "description": description,
                        "price": Decimal(price),
                        "preparation_time": prep_time,
                        "stock": options["stock"],
                    },
                )
                if is_new:
                    item.tags.set([tags[tag] for tag in dish_tags])
                created_items += int(is_new)

        created_promos = sum(
            int(PromoCode.objects.get_or_create(code=promo["code"], defaults=promo)[1])
            for promo in PROMOS
        )

        # Cache invalidation on commit, so the seeded menu is visible immediately.
        from menu import cache as menu_cache

        transaction.on_commit(menu_cache.invalidate)

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {created_items} new dish(es) and {created_promos} promo code(s)."
            )
        )
