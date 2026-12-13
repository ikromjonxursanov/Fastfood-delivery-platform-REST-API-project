from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from menu.models import Category, MenuItem

MENU = {
    "Burgers": [
        ("Cheeseburger", "Beef patty, cheddar, pickles", "35000.00", 10),
        ("Chicken burger", "Crispy chicken fillet", "30000.00", 12),
        ("Double beef", "Two beef patties", "52000.00", 10),
    ],
    "Pizza": [
        ("Pepperoni", "Pepperoni and mozzarella", "75000.00", 20),
        ("Four cheese", "Mozzarella, cheddar, parmesan, blue cheese", "82000.00", 18),
    ],
    "Drinks": [
        ("Cola 0.5", "Chilled", "10000.00", 5),
        ("Fresh orange juice", "Squeezed to order", "22000.00", 7),
    ],
}


class Command(BaseCommand):
    help = "Populate the menu with demo categories and dishes."

    @transaction.atomic
    def handle(self, *args, **options):
        created = 0
        for category_name, dishes in MENU.items():
            category, _ = Category.objects.get_or_create(name=category_name)
            for name, description, price, prep_time in dishes:
                _, is_new = MenuItem.objects.get_or_create(
                    category=category,
                    name=name,
                    defaults={
                        "description": description,
                        "price": Decimal(price),
                        "preparation_time": prep_time,
                        "stock": 50,
                    },
                )
                created += int(is_new)

        self.stdout.write(self.style.SUCCESS(f"Menu seeded: {created} new dish(es)."))
