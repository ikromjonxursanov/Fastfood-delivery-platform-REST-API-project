"""Serializers for the users app: validation and representation only.

No serializer here writes to the database - ``create``/``update`` delegate to
``users.services``. Keeping persistence out of serializers means the same rule
applies whether an order comes from the API, a management command or a task.
"""

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.tokens import RefreshToken

from . import services
from .models import Profile, phone_validator

User = get_user_model()


class UserSerializer(serializers.ModelSerializer):
    """Public view of a user. The password hash is never a field here."""

    class Meta:
        model = User
        fields = ["id", "username", "email", "first_name", "last_name"]
        read_only_fields = ["id", "username", "email"]


class ProfileSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)
    role_display = serializers.CharField(source="get_role_display", read_only=True)

    class Meta:
        model = Profile
        fields = [
            "id",
            "user",
            "role",
            "role_display",
            "phone_number",
            "address",
            "created_at",
        ]
        # ``role`` is read-only so a customer cannot promote themselves by
        # PATCHing their own profile. The service layer refuses it as well.
        read_only_fields = ["id", "role", "role_display", "created_at"]

    def update(self, instance, validated_data):
        return services.update_profile(profile=instance, **validated_data)


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(
        write_only=True,
        validators=[validate_password],
        style={"input_type": "password"},
    )
    password2 = serializers.CharField(
        write_only=True,
        label="Password confirmation",
        style={"input_type": "password"},
    )
    phone_number = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=13,
        validators=[phone_validator],
    )
    address = serializers.CharField(required=False, allow_blank=True, max_length=200)

    class Meta:
        model = User
        fields = ["username", "email", "password", "password2", "phone_number", "address"]
        extra_kwargs = {"email": {"required": True}}

    def validate_username(self, value):
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("This username is already taken.")
        return value

    def validate_email(self, value):
        # A friendly pre-check; the partial unique index on lower(email) is the
        # real guarantee, enforced in services.register_customer.
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("This email is already registered.")
        return value.lower()

    def validate(self, attrs):
        if attrs["password"] != attrs.pop("password2"):
            raise serializers.ValidationError({"password2": "Passwords do not match."})
        return attrs

    def create(self, validated_data):
        return services.register_customer(**validated_data)

    def to_representation(self, instance):
        return ProfileSerializer(instance.profile, context=self.context).data


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField(write_only=True)

    def validate_refresh(self, value):
        try:
            token = RefreshToken(value)
        except TokenError:
            raise serializers.ValidationError("Token is invalid or already blacklisted.") from None

        # A refresh token is a credential: only its owner may revoke it.
        # Without this check any authenticated user holding a leaked token could
        # force-log-out the account it belongs to.
        request = self.context.get("request")
        if request and str(token.get("user_id")) != str(request.user.id):
            raise serializers.ValidationError("This token does not belong to you.")

        self.token = token
        return value

    def save(self, **kwargs):
        self.token.blacklist()


class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    """Adds username and role claims so the frontend can render role-aware UI.

    The claims are a convenience for rendering only. Authorisation always reads
    the role from the database, so a demoted user cannot keep elevated access by
    holding on to an old token.
    """

    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token["username"] = user.username
        profile = getattr(user, "profile", None)
        token["role"] = profile.role if profile else Profile.Role.CUSTOMER
        return token
