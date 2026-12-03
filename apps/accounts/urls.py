from django.urls import path

from . import views
from . import staff_views

urlpatterns = [
    path("auth/register/", views.RegisterView.as_view(), name="register"),
    path("auth/login/", views.LoginView.as_view(), name="login"),
    path("auth/refresh/", views.RefreshView.as_view(), name="refresh"),
    path("auth/logout/", views.LogoutView.as_view(), name="logout"),
    path("auth/me/", views.MeView.as_view(), name="me"),
    path("auth/password/change/", views.PasswordChangeView.as_view(), name="password-change"),
    path("auth/password-reset/", views.PasswordResetView.as_view(), name="password-reset"),
    path("auth/password-reset/confirm/", views.PasswordResetConfirmView.as_view(), name="password-reset-confirm"),
    path("admin/auth/signup/", views.AdminSignupView.as_view(), name="admin-signup"),
    path("admin/auth/login/", views.AdminLoginView.as_view(), name="admin-login"),
    path("admin/auth/refresh/", views.AdminRefreshView.as_view(), name="admin-refresh"),
    path("admin/auth/logout/", views.AdminLogoutView.as_view(), name="admin-logout"),
    path("admin/auth/me/", views.AdminMeView.as_view(), name="admin-me"),
    path("admin/auth/password/change/", views.AdminPasswordChangeView.as_view(), name="admin-password-change"),
    path("admin/auth/invite/", staff_views.AdminInviteView.as_view(), name="admin-invite"),
    path("admin/staff/", staff_views.AdminStaffView.as_view(), name="admin-staff"),
    path("admin/staff/invites/", staff_views.AdminStaffInviteListView.as_view(), name="admin-staff-invites"),
    path("admin/staff/invites/<str:public_id>/", staff_views.AdminStaffInviteView.as_view(), name="admin-staff-invite"),
    path(
        "admin/staff/invites/<str:public_id>/resend/",
        staff_views.AdminStaffInviteResendView.as_view(),
        name="admin-staff-invite-resend",
    ),
    path("admin/staff/sign-ins/", staff_views.AdminSignInListView.as_view(), name="admin-staff-sign-ins"),
    path("admin/staff/<str:public_id>/", staff_views.AdminStaffMemberView.as_view(), name="admin-staff-member"),
    path("addresses/", views.AddressListView.as_view(), name="addresses"),
    path("addresses/<str:public_id>/", views.AddressDetailView.as_view(), name="address"),
    path("addresses/<str:public_id>/default/", views.AddressDefaultView.as_view(), name="address-default"),
]
