from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from rest_framework import serializers
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.tokens import RefreshToken

from .models import Profile, phone_validator

User = get_user_model()


class UserSerializer(serializers.ModelSerializer):
    """Public representation of a user. Never exposes the password hash."""

    class Meta:
        model = User
        fields = ["id", "username", "email", "first_name", "last_name"]
        read_only_fields = ["id", "username"]


class ProfileSerializer(serializers.ModelSerializer):
    user = UserSerializer(read_only=True)

    class Meta:
        model = Profile
        fields = ["id", "user", "role", "phone_number", "address", "created_at"]
        # The role is intentionally read-only: a customer must not be able to
        # promote themselves to admin by PATCHing their own profile.
        read_only_fields = ["id", "role", "created_at"]


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, validators=[validate_password])
    password2 = serializers.CharField(write_only=True, label="Password confirmation")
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
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("This email is already registered.")
        return value

    def validate(self, attrs):
        if attrs["password"] != attrs.pop("password2"):
            raise serializers.ValidationError({"password2": "Passwords do not match."})
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        profile_data = {
            "phone_number": validated_data.pop("phone_number", ""),
            "address": validated_data.pop("address", ""),
        }
        user = User.objects.create_user(**validated_data)
        # The profile itself is created by the post_save signal in users/signals.py,
        # so here we only fill in the optional contact details.
        profile = user.profile
        profile.phone_number = profile_data["phone_number"]
        profile.address = profile_data["address"]
        profile.save(update_fields=["phone_number", "address", "updated_at"])
        return user

    def to_representation(self, instance):
        return ProfileSerializer(instance.profile).data


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField(write_only=True)

    def validate_refresh(self, value):
        try:
            self.token = RefreshToken(value)
        except TokenError:
            raise serializers.ValidationError("Token is invalid or already blacklisted.") from None
        return value

    def save(self, **kwargs):
        self.token.blacklist()


class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    """Adds the username and role to the access token payload.

    This lets the frontend render role-specific UI without an extra request.
    """

    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token["username"] = user.username
        token["role"] = user.profile.role if hasattr(user, "profile") else None
        return token
