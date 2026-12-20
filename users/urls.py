from django.urls import path

from .views import (
    CustomTokenObtainPairView,
    LogoutView,
    ProfileView,
    RegisterView,
    ThrottledTokenRefreshView,
    ThrottledTokenVerifyView,
)

app_name = "users"

urlpatterns = [
    path("register/", RegisterView.as_view(), name="register"),
    path("login/", CustomTokenObtainPairView.as_view(), name="login"),
    path("token/refresh/", ThrottledTokenRefreshView.as_view(), name="token-refresh"),
    path("token/verify/", ThrottledTokenVerifyView.as_view(), name="token-verify"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("me/", ProfileView.as_view(), name="me"),
]
