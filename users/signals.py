from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import Profile


@receiver(post_save, sender=settings.AUTH_USER_MODEL, dispatch_uid="users.create_profile")
def create_profile(sender, instance, created, **kwargs):
    """Guarantee ``user.profile`` exists for every user, superusers included.

    A signal rather than an override of ``create_user`` because users are also
    created by ``createsuperuser``, by fixtures and by the admin - all of which
    bypass any application-level helper.
    """
    if created:
        role = Profile.Role.ADMIN if instance.is_superuser else Profile.Role.CUSTOMER
        Profile.objects.get_or_create(user=instance, defaults={"role": role})
