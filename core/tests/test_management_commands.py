import pytest
from django.core.management import call_command
from django.db.utils import OperationalError

pytestmark = pytest.mark.django_db


class TestWaitForDb:
    def test_returns_immediately_when_the_database_is_up(self, capsys):
        call_command("wait_for_db")

        assert "available" in capsys.readouterr().out

    def test_retries_before_giving_up(self, monkeypatch, capsys):
        """A managed database can be briefly unreachable during failover."""
        attempts = {"n": 0}

        def flaky():
            attempts["n"] += 1
            if attempts["n"] < 3:
                raise OperationalError("starting up")

        monkeypatch.setattr(
            "django.db.backends.base.base.BaseDatabaseWrapper.ensure_connection",
            lambda self: flaky(),
        )
        monkeypatch.setattr("time.sleep", lambda _: None)

        call_command("wait_for_db", interval=0)

        assert attempts["n"] == 3
        assert "available" in capsys.readouterr().out

    def test_exits_non_zero_after_the_timeout(self, monkeypatch):
        monkeypatch.setattr(
            "django.db.backends.base.base.BaseDatabaseWrapper.ensure_connection",
            lambda self: (_ for _ in ()).throw(OperationalError("down")),
        )
        monkeypatch.setattr("time.sleep", lambda _: None)

        with pytest.raises(SystemExit, match="unreachable"):
            call_command("wait_for_db", timeout=0, interval=0)


class TestSeedMenu:
    def test_creates_the_demo_menu(self, capsys):
        from menu.models import Category, MenuItem, Tag
        from orders.models import PromoCode

        call_command("seed_menu")

        assert Category.objects.count() == 4
        assert MenuItem.objects.count() == 11
        assert Tag.objects.count() == 4
        assert PromoCode.objects.count() == 2
        assert "Seeded" in capsys.readouterr().out

    def test_is_idempotent(self):
        from menu.models import MenuItem

        call_command("seed_menu")
        call_command("seed_menu")

        assert MenuItem.objects.count() == 11

    def test_dishes_get_their_tags(self):
        from menu.models import MenuItem

        call_command("seed_menu")

        spicy = MenuItem.objects.get(name="Spicy chicken")
        assert {tag.slug for tag in spicy.tags.all()} == {"spicy", "new"}

    def test_the_stock_level_is_configurable(self):
        from menu.models import MenuItem

        call_command("seed_menu", stock=7)

        assert MenuItem.objects.filter(stock=7).count() == 11
