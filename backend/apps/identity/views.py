from __future__ import annotations

from datetime import timedelta
from typing import Any, cast
from uuid import UUID, uuid4

from django.db import IntegrityError, transaction
from django.db.models import F, Prefetch, Q, QuerySet
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api_types import AuthenticatedRequest as Request
from apps.core.errors import (
    ConflictError,
    NotFoundError,
    UnprocessableEntityError,
)
from apps.core.errors import (
    exception_handler as app_exception_handler,
)
from apps.core.pagination import StableCursorPagination
from apps.core.requests import request_id, source_ip
from apps.core.tenant import set_platform_context, set_school_context
from apps.identity.invitation_delivery import create_invitation_delivery_request
from apps.identity.invitation_lifecycle import (
    active_invitation_reservation,
    expire_invitation,
    retire_expired_invitations,
    revoke_invitation_reservation,
)
from apps.identity.invitations import (
    invitation_id_from_token,
    token_digest,
    token_for,
    token_matches,
)
from apps.identity.models import (
    Invitation,
    InvitationStatus,
    Membership,
    MembershipStatus,
    School,
    SchoolContact,
    SchoolStatus,
    User,
    UserStatus,
)
from apps.identity.serializers import (
    AdminMembershipPageSerializer,
    AdminMembershipSerializer,
    InvitationAcceptSerializer,
    InvitationCreateSerializer,
    InvitationPageSerializer,
    InvitationSerializer,
    MembershipCreateSerializer,
    MembershipPageSerializer,
    MembershipSerializer,
    MembershipStatusSerializer,
    MeResponseSerializer,
    SchoolContactArchiveSerializer,
    SchoolContactMutationSerializer,
    SchoolContactPageSerializer,
    SchoolContactSerializer,
    SchoolContactUpdateSerializer,
    SchoolCreateSerializer,
    SchoolOnboardingSerializer,
    SchoolPageSerializer,
    SchoolSerializer,
    UserCreateSerializer,
    UserPageSerializer,
    UserReasonSerializer,
    UserSerializer,
)
from apps.rbac.models import (
    Role,
    RoleAssignment,
    RoleScope,
    effective_role_assignment_q,
)
from apps.rbac.services import (
    activate_platform_access,
    activate_school_access,
    assert_user_can_be_suspended,
    create_role_assignment,
    effective_membership_access,
    effective_platform_access,
    has_permission,
    record_audit_event,
    require_any_permission,
)


def _paginate(
    request: Request,
    queryset: QuerySet[Any],
    serializer_class: type,
) -> Response:
    paginator = StableCursorPagination()
    page = cast(list[Any], paginator.paginate_queryset(queryset, request))
    serializer = serializer_class(page, many=True)
    return paginator.get_paginated_response(serializer.data)


class AuthMeView(APIView):
    throttle_scope = "auth"

    @extend_schema(responses=MeResponseSerializer)
    def get(self, request: Request) -> Response:
        user = request.user
        roles, permissions = effective_platform_access(user)
        memberships = list(
            Membership.objects.filter(user=user)
            .select_related("school", "user")
            .order_by("-created_at", "-id")
        )
        membership_data: list[dict[str, object]] = []
        for membership in memberships:
            membership_roles, membership_permissions = effective_membership_access(membership)
            membership_data.append(
                {
                    "id": membership.id,
                    "status": membership.status,
                    "school": membership.school,
                    "role_codes": membership_roles,
                    "permission_codes": membership_permissions,
                }
            )
        payload = {
            "user": {
                "id": user.id,
                "email": user.email,
                "full_name": user.full_name,
                "status": user.status,
            },
            "platform": {
                "role_codes": roles,
                "permission_codes": permissions,
            },
            "memberships": membership_data,
        }
        return Response(MeResponseSerializer(payload).data)


class UserListCreateView(APIView):
    throttle_scope = "mutations"

    @extend_schema(operation_id="users_list", responses=UserPageSerializer)
    def get(self, request: Request) -> Response:
        activate_platform_access(request.user, "platform.users.read")
        queryset = User.objects.all().order_by("-created_at", "-id")
        status_filter = request.query_params.get("status")
        query = request.query_params.get("q", "").strip()
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        if query:
            queryset = queryset.filter(Q(email__icontains=query) | Q(full_name__icontains=query))
        return _paginate(request, queryset, UserSerializer)

    @extend_schema(request=UserCreateSerializer, responses={201: UserSerializer})
    @transaction.atomic
    def post(self, request: Request) -> Response:
        activate_platform_access(request.user, "platform.users.manage")
        serializer = UserCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            user = User.objects.create_user(**serializer.validated_data)
        except IntegrityError as exc:
            raise ConflictError(message="A user with this email or Auth0 identity exists.") from exc
        record_audit_event(
            actor=request.user,
            school=None,
            action="user.created",
            target_type="user",
            target_id=str(user.id),
            metadata={"email": user.email, "status": user.status},
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)


class UserDetailView(APIView):
    @extend_schema(operation_id="users_retrieve", responses=UserSerializer)
    def get(self, request: Request, user_id: UUID) -> Response:
        activate_platform_access(request.user, "platform.users.read")
        try:
            user = User.objects.get(id=user_id)
        except User.DoesNotExist as exc:
            raise NotFoundError() from exc
        return Response(UserSerializer(user).data)


class UserSuspendView(APIView):
    throttle_scope = "mutations"

    @extend_schema(request=UserReasonSerializer, responses=UserSerializer)
    @transaction.atomic
    def post(self, request: Request, user_id: UUID) -> Response:
        activate_platform_access(request.user, "platform.users.manage")
        serializer = UserReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            user = User.objects.select_for_update().get(id=user_id)
        except User.DoesNotExist as exc:
            raise NotFoundError() from exc
        if user.status == UserStatus.SUSPENDED:
            raise ConflictError(message="The user is already suspended.")
        assert_user_can_be_suspended(user)
        user.status = UserStatus.SUSPENDED
        user.suspended_at = timezone.now()
        user.suspension_reason = serializer.validated_data["reason"]
        user.save(
            update_fields=[
                "status",
                "suspended_at",
                "suspension_reason",
                "updated_at",
            ]
        )
        record_audit_event(
            actor=request.user,
            school=None,
            action="user.suspended",
            target_type="user",
            target_id=str(user.id),
            metadata={"reason": serializer.validated_data["reason"]},
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return Response(UserSerializer(user).data)


class UserReactivateView(APIView):
    throttle_scope = "mutations"

    @extend_schema(request=UserReasonSerializer, responses=UserSerializer)
    @transaction.atomic
    def post(self, request: Request, user_id: UUID) -> Response:
        activate_platform_access(request.user, "platform.users.manage")
        serializer = UserReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            user = User.objects.select_for_update().get(id=user_id)
        except User.DoesNotExist as exc:
            raise NotFoundError() from exc
        if user.status != UserStatus.SUSPENDED:
            raise ConflictError(message="Only a suspended user can be reactivated.")
        if not user.auth0_subject:
            raise UnprocessableEntityError(
                details={"auth0_subject": "The user must be linked to Auth0 first."}
            )
        user.status = UserStatus.ACTIVE
        user.suspended_at = None
        user.suspension_reason = ""
        user.save(
            update_fields=[
                "status",
                "suspended_at",
                "suspension_reason",
                "updated_at",
            ]
        )
        record_audit_event(
            actor=request.user,
            school=None,
            action="user.reactivated",
            target_type="user",
            target_id=str(user.id),
            metadata={"reason": serializer.validated_data["reason"]},
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return Response(UserSerializer(user).data)


class SchoolListCreateView(APIView):
    throttle_scope = "mutations"

    @extend_schema(operation_id="schools_list", responses=SchoolPageSerializer)
    def get(self, request: Request) -> Response:
        if has_permission(request.user, "platform.schools.read"):
            set_platform_context()
            queryset = School.objects.all()
        else:
            school_ids = (
                Membership.objects.filter(
                    effective_role_assignment_q("user__role_assignments__"),
                    user=request.user,
                    status=MembershipStatus.ACTIVE,
                    school__status=SchoolStatus.ACTIVE,
                    user__role_assignments__school_id=F("school_id"),
                    user__role_assignments__revoked_at__isnull=True,
                    user__role_assignments__role__permissions__code=("school.profile.read"),
                )
                .order_by()
                .values("school_id")
                .distinct()
            )
            queryset = School.objects.filter(id__in=school_ids)
        status_filter = request.query_params.get("status")
        query = request.query_params.get("q", "").strip()
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        if query:
            queryset = queryset.filter(Q(name__icontains=query) | Q(slug__icontains=query))
        return _paginate(request, queryset.order_by("-created_at", "-id"), SchoolSerializer)

    @extend_schema(request=SchoolCreateSerializer, responses={201: SchoolSerializer})
    @transaction.atomic
    def post(self, request: Request) -> Response:
        activate_platform_access(request.user, "platform.schools.manage")
        serializer = SchoolCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            school = serializer.save(status=SchoolStatus.DRAFT)
        except IntegrityError as exc:
            raise ConflictError(message="A school with this slug already exists.") from exc
        record_audit_event(
            actor=request.user,
            school=school,
            action="school.created",
            target_type="school",
            target_id=str(school.id),
            metadata={"slug": school.slug},
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return Response(SchoolSerializer(school).data, status=status.HTTP_201_CREATED)


class SchoolDetailView(APIView):
    @staticmethod
    def _get(request: Request, school_id: UUID, *, write: bool = False) -> School:
        set_school_context(school_id)
        codes = (
            ("platform.schools.manage", "school.profile.manage")
            if write
            else ("platform.schools.read", "school.profile.read")
        )
        require_any_permission(request.user, codes, school_id)
        try:
            return School.objects.get(id=school_id)
        except School.DoesNotExist as exc:
            raise NotFoundError() from exc

    @extend_schema(operation_id="schools_retrieve", responses=SchoolSerializer)
    def get(self, request: Request, school_id: UUID) -> Response:
        return Response(SchoolSerializer(self._get(request, school_id)).data)

    @extend_schema(request=SchoolSerializer, responses=SchoolSerializer)
    @transaction.atomic
    def patch(self, request: Request, school_id: UUID) -> Response:
        school = self._get(request, school_id, write=True)
        protected = {
            "status",
            "settlement_readiness",
            "payment_subaccount_reference",
        }
        supplied_protected = sorted(protected.intersection(request.data))
        if supplied_protected:
            raise UnprocessableEntityError(
                code="protected_school_fields",
                message="School lifecycle and provider-derived fields use dedicated APIs.",
                details={
                    field: "This field cannot be changed through the school profile."
                    for field in supplied_protected
                },
            )
        serializer = SchoolSerializer(school, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        changed = sorted(serializer.validated_data)
        school = serializer.save()
        record_audit_event(
            actor=request.user,
            school=school,
            action="school.profile.updated",
            target_type="school",
            target_id=str(school.id),
            metadata={"changed_fields": changed},
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return Response(SchoolSerializer(school).data)


class SchoolContactListCreateView(APIView):
    throttle_scope = "mutations"

    @staticmethod
    def _authorise(request: Request, school_id: UUID, *, write: bool) -> None:
        codes = (
            ("platform.schools.manage", "school.profile.manage")
            if write
            else ("platform.schools.read", "school.profile.read")
        )
        activate_school_access(request.user, school_id, codes)

    @staticmethod
    def _demote_primary_contacts(
        *,
        school: School,
        exclude_contact_id: UUID | None = None,
    ) -> list[SchoolContact]:
        queryset = SchoolContact.objects.select_for_update().filter(
            school=school,
            is_primary=True,
            archived_at__isnull=True,
        )
        if exclude_contact_id is not None:
            queryset = queryset.exclude(id=exclude_contact_id)
        contacts = list(queryset)
        for contact in contacts:
            contact.is_primary = False
            contact.save(update_fields=["is_primary", "updated_at"])
        return contacts

    @staticmethod
    def _audit_primary_demotions(
        *,
        request: Request,
        school: School,
        contacts: list[SchoolContact],
        replacement: SchoolContact,
        reason: str,
    ) -> None:
        for contact in contacts:
            record_audit_event(
                actor=request.user,
                school=school,
                action="school_contact.primary.unset",
                target_type="school_contact",
                target_id=str(contact.id),
                metadata={
                    "reason": reason,
                    "replacement_contact_id": str(replacement.id),
                },
                request_id=request_id(request),
                ip_address=source_ip(request),
            )

    @extend_schema(
        operation_id="school_contacts_list",
        parameters=[
            OpenApiParameter(
                name="cursor",
                type=str,
                location=OpenApiParameter.QUERY,
                description="Opaque cursor returned by the previous page.",
            ),
            OpenApiParameter(
                name="page_size",
                type=int,
                location=OpenApiParameter.QUERY,
                description="Page size from 1 to 100.",
            ),
            OpenApiParameter(
                name="q",
                type=str,
                location=OpenApiParameter.QUERY,
                description="Search name, email, phone, or job title.",
            ),
            OpenApiParameter(
                name="include_archived",
                type=bool,
                location=OpenApiParameter.QUERY,
                description="Include archived contact history when true.",
            ),
        ],
        responses=SchoolContactPageSerializer,
    )
    def get(self, request: Request, school_id: UUID) -> Response:
        self._authorise(request, school_id, write=False)
        include_archived = request.query_params.get("include_archived", "false").lower()
        if include_archived not in {"true", "false"}:
            raise UnprocessableEntityError(details={"include_archived": "Use true or false."})
        queryset = SchoolContact.objects.filter(school_id=school_id)
        if include_archived == "false":
            queryset = queryset.filter(archived_at__isnull=True)
        query = request.query_params.get("q", "").strip()
        if query:
            queryset = queryset.filter(
                Q(name__icontains=query)
                | Q(email__icontains=query)
                | Q(phone__icontains=query)
                | Q(job_title__icontains=query)
            )
        return _paginate(
            request,
            queryset.order_by("-created_at", "-id"),
            SchoolContactSerializer,
        )

    @extend_schema(
        operation_id="school_contacts_create",
        request=SchoolContactMutationSerializer,
        responses={201: SchoolContactSerializer},
    )
    @transaction.atomic
    def post(self, request: Request, school_id: UUID) -> Response:
        self._authorise(request, school_id, write=True)
        serializer = SchoolContactMutationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reason = str(serializer.validated_data["reason"])
        try:
            school = School.objects.select_for_update().get(id=school_id)
        except School.DoesNotExist as exc:
            raise NotFoundError() from exc
        demoted: list[SchoolContact] = []
        if serializer.validated_data.get("is_primary", False):
            demoted = self._demote_primary_contacts(school=school)
        try:
            with transaction.atomic():
                contact = serializer.save(school=school)
        except IntegrityError as exc:
            raise ConflictError(
                code="primary_contact_conflict",
                message="The school already has a primary contact.",
            ) from exc
        self._audit_primary_demotions(
            request=request,
            school=school,
            contacts=demoted,
            replacement=contact,
            reason=reason,
        )
        record_audit_event(
            actor=request.user,
            school=school,
            action="school_contact.created",
            target_type="school_contact",
            target_id=str(contact.id),
            metadata={
                "reason": reason,
                "is_primary": contact.is_primary,
            },
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return Response(
            SchoolContactSerializer(contact).data,
            status=status.HTTP_201_CREATED,
        )


class SchoolContactDetailView(APIView):
    throttle_scope = "mutations"

    @staticmethod
    def _authorise(request: Request, school_id: UUID, *, write: bool) -> None:
        SchoolContactListCreateView._authorise(request, school_id, write=write)

    @staticmethod
    def _get(school_id: UUID, contact_id: UUID, *, lock: bool = False) -> SchoolContact:
        queryset = SchoolContact.objects.select_related("school")
        if lock:
            queryset = queryset.select_for_update()
        try:
            return queryset.get(id=contact_id, school_id=school_id)
        except SchoolContact.DoesNotExist as exc:
            raise NotFoundError() from exc

    @extend_schema(
        operation_id="school_contacts_retrieve",
        responses=SchoolContactSerializer,
    )
    def get(self, request: Request, school_id: UUID, contact_id: UUID) -> Response:
        self._authorise(request, school_id, write=False)
        return Response(SchoolContactSerializer(self._get(school_id, contact_id)).data)

    @extend_schema(
        operation_id="school_contacts_update",
        request=SchoolContactUpdateSerializer,
        responses=SchoolContactSerializer,
    )
    @transaction.atomic
    def patch(self, request: Request, school_id: UUID, contact_id: UUID) -> Response:
        self._authorise(request, school_id, write=True)
        try:
            school = School.objects.select_for_update().get(id=school_id)
        except School.DoesNotExist as exc:
            raise NotFoundError() from exc
        contact = self._get(school_id, contact_id, lock=True)
        if contact.archived_at is not None:
            raise ConflictError(
                code="school_contact_archived",
                message="Archived contacts cannot be changed.",
            )
        serializer = SchoolContactUpdateSerializer(
            contact,
            data=request.data,
        )
        serializer.is_valid(raise_exception=True)
        reason = str(serializer.validated_data["reason"])
        changed_fields = sorted(
            field
            for field, value in serializer.validated_data.items()
            if field != "reason" and getattr(contact, field) != value
        )
        demoted: list[SchoolContact] = []
        if serializer.validated_data.get("is_primary") is True:
            demoted = SchoolContactListCreateView._demote_primary_contacts(
                school=school,
                exclude_contact_id=contact.id,
            )
        try:
            with transaction.atomic():
                contact = serializer.save()
        except IntegrityError as exc:
            raise ConflictError(
                code="primary_contact_conflict",
                message="The school already has a primary contact.",
            ) from exc
        SchoolContactListCreateView._audit_primary_demotions(
            request=request,
            school=school,
            contacts=demoted,
            replacement=contact,
            reason=reason,
        )
        record_audit_event(
            actor=request.user,
            school=school,
            action="school_contact.updated",
            target_type="school_contact",
            target_id=str(contact.id),
            metadata={
                "reason": reason,
                "changed_fields": changed_fields,
            },
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return Response(SchoolContactSerializer(contact).data)


class SchoolContactArchiveView(APIView):
    throttle_scope = "mutations"

    @extend_schema(
        operation_id="school_contacts_archive",
        request=SchoolContactArchiveSerializer,
        responses=SchoolContactSerializer,
    )
    @transaction.atomic
    def post(
        self,
        request: Request,
        school_id: UUID,
        contact_id: UUID,
    ) -> Response:
        SchoolContactListCreateView._authorise(request, school_id, write=True)
        serializer = SchoolContactArchiveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            school = School.objects.select_for_update().get(id=school_id)
        except School.DoesNotExist as exc:
            raise NotFoundError() from exc
        contact = SchoolContactDetailView._get(school_id, contact_id, lock=True)
        if contact.archived_at is not None:
            raise ConflictError(
                code="school_contact_archived",
                message="The contact is already archived.",
            )
        was_primary = contact.is_primary
        contact.is_primary = False
        contact.archived_at = timezone.now()
        contact.archive_reason = serializer.validated_data["reason"]
        contact.save(
            update_fields=[
                "is_primary",
                "archived_at",
                "archive_reason",
                "updated_at",
            ]
        )
        record_audit_event(
            actor=request.user,
            school=school,
            action="school_contact.archived",
            target_type="school_contact",
            target_id=str(contact.id),
            metadata={
                "reason": serializer.validated_data["reason"],
                "was_primary": was_primary,
            },
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return Response(SchoolContactSerializer(contact).data)


class SchoolOnboardingView(APIView):
    throttle_scope = "mutations"

    @extend_schema(request=SchoolOnboardingSerializer, responses=SchoolSerializer)
    @transaction.atomic
    def patch(self, request: Request, school_id: UUID) -> Response:
        activate_platform_access(request.user, "platform.schools.manage")
        set_school_context(school_id)
        if "settlement_readiness" in request.data:
            raise UnprocessableEntityError(
                code="provider_derived_field",
                message="Settlement readiness is derived from the verified payment provider.",
                details={
                    "settlement_readiness": (
                        "Link or refresh the school's Paystack payment account instead."
                    )
                },
            )
        serializer = SchoolOnboardingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            school = School.objects.select_for_update().get(id=school_id)
        except School.DoesNotExist as exc:
            raise NotFoundError() from exc
        if school.status in {SchoolStatus.ACTIVE, SchoolStatus.SUSPENDED}:
            raise ConflictError(message="Onboarding cannot change in the current school state.")
        school.status = SchoolStatus.ONBOARDING
        school.onboarding_step = serializer.validated_data["onboarding_step"]
        if serializer.validated_data["completed"]:
            school.onboarding_completed_at = timezone.now()
        school.save()
        record_audit_event(
            actor=request.user,
            school=school,
            action="school.onboarding.updated",
            target_type="school",
            target_id=str(school.id),
            metadata={
                "step": school.onboarding_step,
                "completed": bool(school.onboarding_completed_at),
            },
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return Response(SchoolSerializer(school).data)


class SchoolActivateView(APIView):
    throttle_scope = "mutations"

    @extend_schema(request=UserReasonSerializer, responses=SchoolSerializer)
    @transaction.atomic
    def post(self, request: Request, school_id: UUID) -> Response:
        activate_platform_access(request.user, "platform.schools.manage")
        set_school_context(school_id)
        serializer = UserReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            school = School.objects.select_for_update().get(id=school_id)
        except School.DoesNotExist as exc:
            raise NotFoundError() from exc
        if school.status not in {SchoolStatus.DRAFT, SchoolStatus.ONBOARDING}:
            raise ConflictError(message="The school cannot be activated from its current state.")
        missing: list[str] = []
        if not school.contact_email:
            missing.append("contact_email")
        if not school.onboarding_completed_at:
            missing.append("onboarding_completed_at")
        if not school.payment_account_ready:
            missing.append("payment_account_ready")
        if missing:
            raise UnprocessableEntityError(
                message="School activation requirements are incomplete.",
                details={"missing": missing},
            )
        school.status = SchoolStatus.ACTIVE
        school.activated_at = timezone.now()
        school.suspended_at = None
        school.suspension_reason = ""
        school.save()
        record_audit_event(
            actor=request.user,
            school=school,
            action="school.activated",
            target_type="school",
            target_id=str(school.id),
            metadata={"reason": serializer.validated_data["reason"]},
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return Response(SchoolSerializer(school).data)


class SchoolSuspendView(APIView):
    throttle_scope = "mutations"

    @extend_schema(request=UserReasonSerializer, responses=SchoolSerializer)
    @transaction.atomic
    def post(self, request: Request, school_id: UUID) -> Response:
        activate_platform_access(request.user, "platform.schools.manage")
        set_school_context(school_id)
        serializer = UserReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            school = School.objects.select_for_update().get(id=school_id)
        except School.DoesNotExist as exc:
            raise NotFoundError() from exc
        if school.status != SchoolStatus.ACTIVE:
            raise ConflictError(message="Only an active school can be suspended.")
        school.status = SchoolStatus.SUSPENDED
        school.suspended_at = timezone.now()
        school.suspension_reason = serializer.validated_data["reason"]
        school.save()
        record_audit_event(
            actor=request.user,
            school=school,
            action="school.suspended",
            target_type="school",
            target_id=str(school.id),
            metadata={"reason": serializer.validated_data["reason"]},
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return Response(SchoolSerializer(school).data)


class SchoolReactivateView(APIView):
    throttle_scope = "mutations"

    @extend_schema(request=UserReasonSerializer, responses=SchoolSerializer)
    @transaction.atomic
    def post(self, request: Request, school_id: UUID) -> Response:
        activate_platform_access(request.user, "platform.schools.manage")
        set_school_context(school_id)
        serializer = UserReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            school = School.objects.select_for_update().get(id=school_id)
        except School.DoesNotExist as exc:
            raise NotFoundError() from exc
        if school.status != SchoolStatus.SUSPENDED:
            raise ConflictError(message="Only a suspended school can be reactivated.")
        if not school.payment_account_ready:
            raise UnprocessableEntityError(
                details={"payment_account_ready": "Payment-account readiness is required."}
            )
        school.status = SchoolStatus.ACTIVE
        school.suspended_at = None
        school.suspension_reason = ""
        school.save()
        record_audit_event(
            actor=request.user,
            school=school,
            action="school.reactivated",
            target_type="school",
            target_id=str(school.id),
            metadata={"reason": serializer.validated_data["reason"]},
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return Response(SchoolSerializer(school).data)


class MembershipListCreateView(APIView):
    throttle_scope = "mutations"

    def _authorise(self, request: Request, school_id: UUID, *, write: bool) -> None:
        codes = (
            ("platform.users.manage", "school.memberships.manage")
            if write
            else ("platform.users.read", "school.memberships.read")
        )
        activate_school_access(request.user, school_id, codes)

    @extend_schema(
        parameters=[
            OpenApiParameter("status", str, required=False),
            OpenApiParameter(
                "q",
                str,
                required=False,
                description="Search member name, email, or school title.",
            ),
        ],
        responses=MembershipPageSerializer,
    )
    def get(self, request: Request, school_id: UUID) -> Response:
        self._authorise(request, school_id, write=False)
        queryset = Membership.objects.filter(school_id=school_id).select_related("school", "user")
        status_filter = request.query_params.get("status")
        query = request.query_params.get("q", "").strip()
        if status_filter:
            queryset = queryset.filter(status=status_filter)
        if query:
            queryset = queryset.filter(
                Q(user__full_name__icontains=query)
                | Q(user__email__icontains=query)
                | Q(title__icontains=query)
            )
        return _paginate(request, queryset, MembershipSerializer)

    @extend_schema(request=MembershipCreateSerializer, responses={201: MembershipSerializer})
    @transaction.atomic
    def post(self, request: Request, school_id: UUID) -> Response:
        self._authorise(request, school_id, write=True)
        serializer = MembershipCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            school = School.objects.get(id=school_id)
            user = User.objects.get(id=serializer.validated_data["user_id"])
        except (School.DoesNotExist, User.DoesNotExist) as exc:
            raise NotFoundError() from exc
        try:
            membership = Membership.objects.create(
                school=school,
                user=user,
                status=serializer.validated_data["status"],
                title=serializer.validated_data.get("title", ""),
                invited_by=request.user,
                activated_at=(
                    timezone.now()
                    if serializer.validated_data["status"] == MembershipStatus.ACTIVE
                    else None
                ),
            )
        except IntegrityError as exc:
            raise ConflictError(
                message="The user already has a membership in this school."
            ) from exc
        record_audit_event(
            actor=request.user,
            school=school,
            action="membership.created",
            target_type="membership",
            target_id=str(membership.id),
            metadata={"user_id": str(user.id), "status": membership.status},
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return Response(MembershipSerializer(membership).data, status=status.HTTP_201_CREATED)


class AdminMembershipListView(APIView):
    @extend_schema(
        operation_id="admin_memberships_list",
        responses=AdminMembershipPageSerializer,
    )
    def get(self, request: Request) -> Response:
        activate_platform_access(request.user, "platform.users.read")
        assignments = RoleAssignment.objects.filter(
            effective_role_assignment_q(),
            revoked_at__isnull=True,
            school_id__isnull=False,
        ).select_related("role")
        queryset = (
            Membership.objects.select_related("school", "user")
            .prefetch_related(
                Prefetch(
                    "user__role_assignments",
                    queryset=assignments,
                    to_attr="_directory_role_assignments",
                )
            )
            .order_by("-created_at", "-id")
        )
        school_id = request.query_params.get("school_id")
        user_id = request.query_params.get("user_id")
        status_filter = request.query_params.get("status")
        query = request.query_params.get("q", "").strip()
        if school_id:
            try:
                queryset = queryset.filter(school_id=UUID(school_id))
            except ValueError:
                from rest_framework.exceptions import ValidationError

                raise ValidationError({"school_id": "Must be a UUID."}) from None
        if user_id:
            try:
                queryset = queryset.filter(user_id=UUID(user_id))
            except ValueError:
                from rest_framework.exceptions import ValidationError

                raise ValidationError({"user_id": "Must be a UUID."}) from None
        if status_filter:
            valid_statuses = {choice for choice, _ in MembershipStatus.choices}
            if status_filter not in valid_statuses:
                from rest_framework.exceptions import ValidationError

                raise ValidationError(
                    {"status": f"Must be one of: {', '.join(sorted(valid_statuses))}."}
                )
            queryset = queryset.filter(status=status_filter)
        if query:
            queryset = queryset.filter(
                Q(user__email__icontains=query)
                | Q(user__full_name__icontains=query)
                | Q(school__name__icontains=query)
                | Q(school__slug__icontains=query)
            )
        return _paginate(request, queryset, AdminMembershipSerializer)


class MembershipStatusView(APIView):
    throttle_scope = "mutations"

    @extend_schema(request=MembershipStatusSerializer, responses=MembershipSerializer)
    @transaction.atomic
    def patch(self, request: Request, school_id: UUID, membership_id: UUID) -> Response:
        activate_school_access(
            request.user,
            school_id,
            ("platform.users.manage", "school.memberships.manage"),
        )
        serializer = MembershipStatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            membership = (
                Membership.objects.select_for_update()
                .select_related("school", "user")
                .get(id=membership_id, school_id=school_id)
            )
        except Membership.DoesNotExist as exc:
            raise NotFoundError() from exc
        previous = membership.status
        desired = serializer.validated_data["status"]
        if desired == previous:
            raise ConflictError(message="The membership already has this status.")
        now = timezone.now()
        membership.status = desired
        membership.status_reason = serializer.validated_data["reason"]
        if desired == MembershipStatus.ACTIVE:
            membership.activated_at = now
            membership.suspended_at = None
            membership.revoked_at = None
        elif desired == MembershipStatus.SUSPENDED:
            membership.suspended_at = now
        elif desired == MembershipStatus.REVOKED:
            membership.revoked_at = now
        membership.save()
        record_audit_event(
            actor=request.user,
            school=membership.school,
            action="membership.status_changed",
            target_type="membership",
            target_id=str(membership.id),
            metadata={
                "from": previous,
                "to": desired,
                "reason": serializer.validated_data["reason"],
            },
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return Response(MembershipSerializer(membership).data)


class InvitationListCreateView(APIView):
    throttle_scope = "mutations"

    @extend_schema(responses=InvitationPageSerializer)
    def get(self, request: Request, school_id: UUID) -> Response:
        activate_school_access(
            request.user,
            school_id,
            ("platform.users.read", "school.memberships.read"),
        )
        queryset = Invitation.objects.filter(school_id=school_id)
        return _paginate(request, queryset, InvitationSerializer)

    @extend_schema(request=InvitationCreateSerializer, responses={201: InvitationSerializer})
    @transaction.atomic
    def post(self, request: Request, school_id: UUID) -> Response:
        activate_school_access(
            request.user,
            school_id,
            ("platform.users.manage", "school.memberships.manage"),
        )
        serializer = InvitationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"].strip().lower()
        role_code = serializer.validated_data["role_code"]
        try:
            school = School.objects.get(id=school_id)
            role = Role.objects.get(code=role_code, scope=RoleScope.SCHOOL)
        except (School.DoesNotExist, Role.DoesNotExist) as exc:
            raise NotFoundError() from exc
        current_request_id = request_id(request)
        current_source_ip = source_ip(request)
        retire_expired_invitations(
            school_id=school.id,
            email=email,
            actor=request.user,
            request_id=current_request_id,
            ip_address=current_source_ip,
        )
        if Invitation.objects.filter(
            school=school,
            email=email,
            status=InvitationStatus.PENDING,
            expires_at__gt=timezone.now(),
        ).exists():
            raise ConflictError(message="A live invitation already exists for this address.")
        user, created = User.objects.get_or_create(
            email=email,
            defaults={
                "full_name": serializer.validated_data["full_name"],
                "status": UserStatus.INVITED,
            },
        )
        if user.status == UserStatus.SUSPENDED:
            raise ConflictError(message="A suspended user cannot be invited.")
        membership, membership_created = Membership.objects.get_or_create(
            school=school,
            user=user,
            defaults={
                "status": MembershipStatus.INVITED,
                "invited_by": request.user,
            },
        )
        if not membership_created and membership.status == MembershipStatus.ACTIVE:
            raise ConflictError(message="The user is already an active school member.")
        invitation_id = uuid4()
        token = token_for(invitation_id)
        try:
            invitation = Invitation.objects.create(
                id=invitation_id,
                school=school,
                email=email,
                full_name=serializer.validated_data["full_name"],
                requested_role_code=role.code,
                token_digest=token_digest(token),
                invited_by=request.user,
                expires_at=timezone.now() + timedelta(days=7),
            )
        except IntegrityError as exc:
            raise ConflictError(
                message="A live invitation already exists for this address."
            ) from exc
        reservation = create_role_assignment(
            actor=request.user,
            user_id=user.id,
            role_code=role.code,
            school_id=school.id,
            reason=f"Reserved by invitation {invitation.id}",
            request_id=current_request_id,
            ip_address=current_source_ip,
            allow_invited=True,
        )
        invitation.reservation_assignment = reservation
        invitation.save(update_fields=["reservation_assignment", "updated_at"])
        create_invitation_delivery_request(
            invitation=invitation,
            requested_by=request.user,
            reason="Initial invitation",
            request_id=current_request_id,
        )
        record_audit_event(
            actor=request.user,
            school=school,
            action="invitation.created",
            target_type="invitation",
            target_id=str(invitation.id),
            metadata={
                "email": email,
                "role_code": role.code,
                "user_created": created,
            },
            request_id=current_request_id,
            ip_address=current_source_ip,
        )
        return Response(InvitationSerializer(invitation).data, status=status.HTTP_201_CREATED)


class InvitationAcceptView(APIView):
    throttle_scope = "auth"

    @extend_schema(request=InvitationAcceptSerializer, responses=MembershipSerializer)
    def post(self, request: Request) -> Response:
        serializer = InvitationAcceptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        token = serializer.validated_data["token"]
        invitation_id = invitation_id_from_token(token)
        current_request_id = request_id(request)
        current_source_ip = source_ip(request)
        terminal_error: ConflictError | None = None
        membership: Membership | None = None
        with transaction.atomic():
            try:
                invitation = (
                    Invitation.objects.select_for_update()
                    .select_related("school", "invited_by")
                    .get(id=invitation_id)
                )
            except Invitation.DoesNotExist as exc:
                raise ConflictError(
                    code="invalid_invitation",
                    message="The invitation token is invalid.",
                ) from exc
            set_school_context(invitation.school_id)
            if not token_matches(invitation, token):
                raise ConflictError(
                    code="invalid_invitation",
                    message="The invitation token is invalid.",
                )
            if invitation.status != InvitationStatus.PENDING:
                raise ConflictError(message="The invitation is no longer pending.")
            if invitation.expires_at <= timezone.now():
                expire_invitation(
                    invitation=invitation,
                    actor=None,
                    reason="Invitation expired before acceptance.",
                    request_id=current_request_id,
                    ip_address=current_source_ip,
                )
                terminal_error = ConflictError(
                    code="invitation_expired",
                    message="The invitation has expired.",
                )
            else:
                if request.user.email != invitation.email:
                    raise ConflictError(
                        code="invitation_identity_mismatch",
                        message=("The invitation does not belong to this authenticated identity."),
                    )
                active_invitation_reservation(invitation)
                membership = Membership.objects.select_for_update().get(
                    school=invitation.school,
                    user=request.user,
                )
                now = timezone.now()
                request.user.status = UserStatus.ACTIVE
                request.user.save(update_fields=["status", "updated_at"])
                membership.status = MembershipStatus.ACTIVE
                membership.activated_at = now
                membership.suspended_at = None
                membership.revoked_at = None
                membership.status_reason = "Invitation accepted"
                membership.save()
                invitation.status = InvitationStatus.ACCEPTED
                invitation.accepted_by = request.user
                invitation.accepted_at = now
                invitation.save(
                    update_fields=[
                        "status",
                        "accepted_by",
                        "accepted_at",
                        "updated_at",
                    ]
                )
                record_audit_event(
                    actor=request.user,
                    school=invitation.school,
                    action="invitation.accepted",
                    target_type="invitation",
                    target_id=str(invitation.id),
                    metadata={
                        "membership_id": str(membership.id),
                        "reservation_assignment_id": str(invitation.reservation_assignment_id),
                    },
                    request_id=current_request_id,
                    ip_address=current_source_ip,
                )
        if terminal_error is not None:
            return app_exception_handler(terminal_error, {"request": request})
        if membership is None:
            raise RuntimeError("Invitation acceptance did not resolve a membership.")
        return Response(MembershipSerializer(membership).data)


class InvitationRevokeView(APIView):
    throttle_scope = "mutations"

    @extend_schema(request=UserReasonSerializer, responses=InvitationSerializer)
    @transaction.atomic
    def post(self, request: Request, school_id: UUID, invitation_id: UUID) -> Response:
        activate_school_access(
            request.user,
            school_id,
            ("platform.users.manage", "school.memberships.manage"),
        )
        serializer = UserReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            invitation = (
                Invitation.objects.select_for_update()
                .select_related("school", "invited_by")
                .get(id=invitation_id, school_id=school_id)
            )
        except Invitation.DoesNotExist as exc:
            raise NotFoundError() from exc
        if invitation.status != InvitationStatus.PENDING:
            raise ConflictError(message="Only a pending invitation can be revoked.")
        current_request_id = request_id(request)
        current_source_ip = source_ip(request)
        revoke_invitation_reservation(
            invitation=invitation,
            actor=request.user,
            reason=serializer.validated_data["reason"],
            request_id=current_request_id,
            ip_address=current_source_ip,
        )
        invitation.status = InvitationStatus.REVOKED
        invitation.revoked_at = timezone.now()
        invitation.save(update_fields=["status", "revoked_at", "updated_at"])
        record_audit_event(
            actor=request.user,
            school=invitation.school,
            action="invitation.revoked",
            target_type="invitation",
            target_id=str(invitation.id),
            metadata={"reason": serializer.validated_data["reason"]},
            request_id=current_request_id,
            ip_address=current_source_ip,
        )
        return Response(InvitationSerializer(invitation).data)


class InvitationResendView(APIView):
    throttle_scope = "mutations"

    @extend_schema(request=UserReasonSerializer, responses=InvitationSerializer)
    @transaction.atomic
    def post(self, request: Request, school_id: UUID, invitation_id: UUID) -> Response:
        activate_school_access(
            request.user,
            school_id,
            ("platform.users.manage", "school.memberships.manage"),
        )
        serializer = UserReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            invitation = (
                Invitation.objects.select_for_update()
                .select_related("school")
                .get(id=invitation_id, school_id=school_id)
            )
        except Invitation.DoesNotExist as exc:
            raise NotFoundError() from exc
        if invitation.status != InvitationStatus.PENDING:
            raise ConflictError(message="Only a pending invitation can be resent.")
        invitation.expires_at = timezone.now() + timedelta(days=7)
        invitation.resend_count += 1
        invitation.last_delivery_requested_at = timezone.now()
        invitation.save(
            update_fields=[
                "expires_at",
                "resend_count",
                "last_delivery_requested_at",
                "updated_at",
            ]
        )
        create_invitation_delivery_request(
            invitation=invitation,
            requested_by=request.user,
            reason=serializer.validated_data["reason"],
            request_id=request_id(request),
        )
        record_audit_event(
            actor=request.user,
            school=invitation.school,
            action="invitation.resend_requested",
            target_type="invitation",
            target_id=str(invitation.id),
            metadata={"reason": serializer.validated_data["reason"]},
            request_id=request_id(request),
            ip_address=source_ip(request),
        )
        return Response(InvitationSerializer(invitation).data, status=status.HTTP_202_ACCEPTED)
