"""Thin views: parse, authorise, delegate, respond."""

from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import generics, status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework_simplejwt.views import (
    TokenObtainPairView,
    TokenRefreshView,
    TokenVerifyView,
)

from core.schema import error_responses

from . import selectors
from .models import Profile
from .serializers import (
    CustomTokenObtainPairSerializer,
    LogoutSerializer,
    ProfileSerializer,
    RegisterSerializer,
)


@extend_schema(
    tags=["auth"],
    summary="Register a customer account",
    description=(
        "Creates a `customer` account. Staff and courier roles are assigned by an "
        "administrator and can never be obtained through this endpoint."
    ),
    responses={201: ProfileSerializer, **error_responses(400, 429)},
    auth=[],
)
class RegisterView(generics.CreateAPIView):
    queryset = Profile.objects.none()  # declared for schema generation only
    serializer_class = RegisterSerializer
    permission_classes = [AllowAny]
    throttle_scope = "auth"


@extend_schema(
    tags=["auth"],
    summary="Obtain an access/refresh token pair",
    description=(
        "Returns a short-lived `access` token and a `refresh` token. Send the access "
        "token as `Authorization: Bearer <token>`. The access token also carries "
        "`username` and `role` claims for UI rendering - never for authorisation."
    ),
    responses=error_responses(400, 401, 429),
    auth=[],
)
class CustomTokenObtainPairView(TokenObtainPairView):
    serializer_class = CustomTokenObtainPairSerializer
    throttle_scope = "auth"


@extend_schema(
    tags=["auth"],
    summary="Rotate a refresh token",
    description=(
        "Returns a new token pair and blacklists the presented refresh token "
        "(rotation with blacklisting), so a stolen refresh token is usable at most once."
    ),
    responses=error_responses(400, 401, 429),
    auth=[],
)
class ThrottledTokenRefreshView(TokenRefreshView):
    throttle_scope = "auth"


@extend_schema(
    tags=["auth"], summary="Verify a token", responses=error_responses(400, 401, 429), auth=[]
)
class ThrottledTokenVerifyView(TokenVerifyView):
    throttle_scope = "auth"


@extend_schema(
    tags=["auth"],
    summary="Log out",
    description=(
        "Blacklists the caller's refresh token. The access token stays valid until it "
        "expires (it is stateless by design) - keep its lifetime short."
    ),
    responses={204: None, **error_responses(400, 401)},
)
class LogoutView(generics.GenericAPIView):
    serializer_class = LogoutSerializer
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(status=status.HTTP_204_NO_CONTENT)


@extend_schema_view(
    get=extend_schema(
        summary="Read own profile", responses={200: ProfileSerializer, **error_responses(401)}
    ),
    put=extend_schema(
        summary="Replace own contact details",
        responses={200: ProfileSerializer, **error_responses(400, 401)},
    ),
    patch=extend_schema(
        summary="Update own contact details",
        responses={200: ProfileSerializer, **error_responses(400, 401)},
    ),
)
@extend_schema(tags=["profile"])
class ProfileView(generics.RetrieveUpdateAPIView):
    """The caller's own profile. There is no endpoint that reads another user's."""

    serializer_class = ProfileSerializer
    permission_classes = [IsAuthenticated]

    def get_object(self):
        # Scoped to request.user, so there is no id to tamper with: this
        # endpoint has no IDOR surface at all.
        return selectors.get_profile_for(self.request.user)
