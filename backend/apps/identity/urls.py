from __future__ import annotations

from django.urls import path

from apps.identity.views import (
    AdminMembershipListView,
    AuthMeView,
    InvitationAcceptView,
    InvitationListCreateView,
    InvitationResendView,
    InvitationRevokeView,
    MembershipListCreateView,
    MembershipStatusView,
    SchoolActivateView,
    SchoolContactArchiveView,
    SchoolContactDetailView,
    SchoolContactListCreateView,
    SchoolDetailView,
    SchoolListCreateView,
    SchoolOnboardingView,
    SchoolReactivateView,
    SchoolSuspendView,
    UserDetailView,
    UserListCreateView,
    UserReactivateView,
    UserSuspendView,
)

urlpatterns = [
    path("auth/me", AuthMeView.as_view(), name="auth-me"),
    path("auth/invitations/accept", InvitationAcceptView.as_view(), name="invitation-accept"),
    path("users", UserListCreateView.as_view(), name="user-list"),
    path("users/<uuid:user_id>", UserDetailView.as_view(), name="user-detail"),
    path("users/<uuid:user_id>/suspend", UserSuspendView.as_view(), name="user-suspend"),
    path("users/<uuid:user_id>/reactivate", UserReactivateView.as_view(), name="user-reactivate"),
    path(
        "admin/memberships",
        AdminMembershipListView.as_view(),
        name="admin-membership-list",
    ),
    path("schools", SchoolListCreateView.as_view(), name="school-list"),
    path("schools/<uuid:school_id>", SchoolDetailView.as_view(), name="school-detail"),
    path(
        "schools/<uuid:school_id>/contacts",
        SchoolContactListCreateView.as_view(),
        name="school-contact-list",
    ),
    path(
        "schools/<uuid:school_id>/contacts/<uuid:contact_id>",
        SchoolContactDetailView.as_view(),
        name="school-contact-detail",
    ),
    path(
        "schools/<uuid:school_id>/contacts/<uuid:contact_id>/archive",
        SchoolContactArchiveView.as_view(),
        name="school-contact-archive",
    ),
    path(
        "schools/<uuid:school_id>/onboarding",
        SchoolOnboardingView.as_view(),
        name="school-onboarding",
    ),
    path(
        "schools/<uuid:school_id>/activate",
        SchoolActivateView.as_view(),
        name="school-activate",
    ),
    path(
        "schools/<uuid:school_id>/suspend",
        SchoolSuspendView.as_view(),
        name="school-suspend",
    ),
    path(
        "schools/<uuid:school_id>/reactivate",
        SchoolReactivateView.as_view(),
        name="school-reactivate",
    ),
    path(
        "schools/<uuid:school_id>/memberships",
        MembershipListCreateView.as_view(),
        name="membership-list",
    ),
    path(
        "schools/<uuid:school_id>/memberships/<uuid:membership_id>",
        MembershipStatusView.as_view(),
        name="membership-status",
    ),
    path(
        "schools/<uuid:school_id>/invitations",
        InvitationListCreateView.as_view(),
        name="invitation-list",
    ),
    path(
        "schools/<uuid:school_id>/invitations/<uuid:invitation_id>/revoke",
        InvitationRevokeView.as_view(),
        name="invitation-revoke",
    ),
    path(
        "schools/<uuid:school_id>/invitations/<uuid:invitation_id>/resend",
        InvitationResendView.as_view(),
        name="invitation-resend",
    ),
]
