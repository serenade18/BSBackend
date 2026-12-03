"""Staff & roles: invite people to /admin, change roles, remove access. Administrators only (roles.py).

Rules: nobody changes their own role or removes their own access, and there is always at least one
active administrator. Removing access signs the person out everywhere.
"""

import hashlib
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from . import services
from .models import StaffInvite, StaffRole, User
from .tokens import revoke_all_sessions

logger = logging.getLogger(__name__)

INVITE_DAYS = 7
EMAIL_HAS_ACCOUNT = "This email already has a Bigstore account. Invite a different email."
OWN_ROLE = "You can't change your own role. Ask another administrator."
OWN_ACCESS = "You can't remove your own access."
LAST_ADMIN = "Bigstore needs at least one administrator. Make someone else an administrator first."
BAD_INVITE = "This invitation has expired, was cancelled or has already been used. Ask an administrator for a new one."
INVITE_CLOSED = "This invitation has already been used or cancelled."


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def staff_members():
    return (
        User.objects.filter(is_staff=True)
        .annotate(last_sign_in=Max("admin_sign_ins__at"))
        .order_by("-is_active", "first_name", "last_name")
    )


def _active_admins():
    return User.objects.filter(is_staff=True, is_active=True, staff_role=StaffRole.ADMIN)


# ---- Invitations -------------------------------------------------------------------------------


def invite_link(token: str) -> str:
    return f"{settings.FRONTEND_URL.rstrip('/')}/admin/invite?token={token}"


def _send(invite: StaffInvite, token: str, by: User | None) -> None:
    from apps.notifications import services as notifications

    notifications.email(
        invite.email,
        "staff_invite",
        {"inviter": by.get_full_name() if by else "A Bigstore administrator",
         "role": invite.get_role_display(), "link": invite_link(token), "days": INVITE_DAYS},
        key=f"staff-invite-{invite.public_id}-{invite.sends}",
    )  # fmt: skip


def _new_token(invite: StaffInvite) -> str:
    token = secrets.token_urlsafe(32)
    invite.token_hash = _hash(token)
    invite.expires_at = timezone.now() + timedelta(days=INVITE_DAYS)
    return token


@transaction.atomic
def invite(email: str, role: str, by: User) -> StaffInvite:
    """Email an invitation. Inviting an email that already has an open invitation replaces it."""
    email = email.strip().lower()
    if User.objects.filter(email__iexact=email).exists():
        raise ValidationError({"email": [EMAIL_HAS_ACCOUNT]})
    now = timezone.now()
    StaffInvite.objects.filter(email__iexact=email, accepted_at=None, cancelled_at=None).update(cancelled_at=now)
    item = StaffInvite(email=email, role=role, invited_by=by)
    token = _new_token(item)
    item.save()
    transaction.on_commit(lambda: _send(item, token, by))
    logger.info("Staff invite %s (%s) sent by %s", item.public_id, role, by.public_id)
    return item


@transaction.atomic
def resend_invite(item: StaffInvite, by: User) -> StaffInvite:
    """A fresh link (the old one stops working) and another 7 days."""
    item = StaffInvite.objects.select_for_update().get(pk=item.pk)
    if item.accepted_at or item.cancelled_at:
        raise ValidationError({"detail": [INVITE_CLOSED]})
    token = _new_token(item)
    item.sends += 1
    item.save(update_fields=["token_hash", "expires_at", "sends", "updated_at"])
    transaction.on_commit(lambda: _send(item, token, by))
    return item


def cancel_invite(item: StaffInvite) -> None:
    if item.accepted_at is None and item.cancelled_at is None:
        item.cancelled_at = timezone.now()
        item.save(update_fields=["cancelled_at", "updated_at"])


def open_invite(token: str) -> StaffInvite:
    item = StaffInvite.objects.filter(token_hash=_hash(token or "")).first()
    if item is None or not item.is_open:
        raise ValidationError({"token": [BAD_INVITE]})
    return item


@transaction.atomic
def accept_invite(token: str, *, first_name: str, last_name: str, phone: str, password: str) -> User:
    """Creates the staff account with the invitation's email and role."""
    item = open_invite(token)
    item = StaffInvite.objects.select_for_update().get(pk=item.pk)
    if not item.is_open:  # accepted a moment ago in another tab
        raise ValidationError({"token": [BAD_INVITE]})
    data = services.Registration(first_name=first_name, last_name=last_name, email=item.email, phone=phone,
                                 password=password)  # fmt: skip
    user = services._create_account(
        data, EMAIL_HAS_ACCOUNT, services.ADMIN_PHONE_TAKEN, is_staff=True, staff_role=item.role
    )
    item.accepted_by, item.accepted_at = user, timezone.now()
    item.save(update_fields=["accepted_by", "accepted_at", "updated_at"])
    logger.info("Staff invite %s accepted by %s", item.public_id, user.public_id)
    return user


# ---- Members -------------------------------------------------------------------------------------


@transaction.atomic
def update_member(member: User, by: User, *, role: str | None = None, active: bool | None = None) -> User:
    member = User.objects.select_for_update().get(pk=member.pk)
    losing_admin = (role is not None and role != StaffRole.ADMIN) or active is False
    if member.pk == by.pk:
        if role is not None and role != member.staff_role:
            raise ValidationError({"role": [OWN_ROLE]})
        if active is False:
            raise ValidationError({"active": [OWN_ACCESS]})
    if losing_admin and member.staff_role == StaffRole.ADMIN and member.is_active:
        others = _active_admins().exclude(pk=member.pk).select_for_update()
        if not others.exists():
            raise ValidationError({"role" if role is not None else "active": [LAST_ADMIN]})
    fields = []
    if role is not None and role != member.staff_role:
        member.staff_role = role
        fields.append("staff_role")
    if active is not None and active != member.is_active:
        member.is_active = active
        fields.append("is_active")
    if fields:
        member.save(update_fields=[*fields, "updated_at"])
        if active is False:
            revoke_all_sessions(member)  # signed out everywhere; the access cookie stops working at once too
        logger.info("Staff %s changed %s by %s", member.public_id, fields, by.public_id)
    return member
