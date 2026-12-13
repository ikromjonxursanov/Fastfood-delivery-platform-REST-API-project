from drf_spectacular.utils import extend_schema
from rest_framework import generics, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework_simplejwt.views import TokenObtainPairView

from .models import Profile
from .serializers import (
    CustomTokenObtainPairSerializer,
    LogoutSerializer,
    ProfileSerializer,
    RegisterSerializer,
)


@extend_schema(tags=["auth"])
class RegisterView(generics.CreateAPIView):
    queryset = Profile.objects.none()
    serializer_class = RegisterSerializer
    permission_classes = [AllowAny]
    throttle_scope = "auth"


@extend_schema(tags=["auth"])
class CustomTokenObtainPairView(TokenObtainPairView):
    serializer_class = CustomTokenObtainPairSerializer
    throttle_scope = "auth"


@extend_schema(tags=["auth"], responses={205: None})
class LogoutView(generics.GenericAPIView):
    """Blacklist the given refresh token so it can no longer be rotated."""

    serializer_class = LogoutSerializer
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(status=status.HTTP_205_RESET_CONTENT)


@extend_schema(tags=["profile"])
class ProfileView(generics.RetrieveUpdateAPIView):
    """Read or update the profile of the currently authenticated user."""

    serializer_class = ProfileSerializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        return Profile.objects.select_related("user").get(user=self.request.user)
