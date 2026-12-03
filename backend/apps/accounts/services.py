"""Account rules. Views and serializers only check the shape of the input; everything else is here.

Errors are Django ValidationErrors keyed by field; the API turns them into 400 {"field": ["message"]}.
"""

import hmac
import logging
from dataclasses import dataclass

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.phone import mask, normalize_phone

from .models import Address, User
from .tokens import BUYER, Kind, kind_of, revoke_all_sessions
from .validators import first_password_problem

logger = logging.getLogger(__name__)

EMAIL_TAKEN = "An account with this email already exists. Sign in instead."
PHONE_TAKEN = "This number is already linked to an account. Sign in instead."
EMAIL_IN_USE = "Another account already uses this email."
PHONE_IN_USE = "Another account already uses this number."
BAD_LOGIN = "That email or phone number and password don't match. Check them and try again."
WRONG_CURRENT_PASSWORD = "That isn't your current password."
SAME_PASSWORD = "Choose a password you haven't used here."
BAD_RESET_LINK = "This reset link has expired or has already been used. Ask for a new one."
ADMIN_SIGNUP_OFF = "Admin sign-up is turned off."
WRONG_ADMIN_CODE = "That admin code isn't right. Ask a Bigstore admin for it."
ADMIN_EMAIL_TAKEN = "An account with this email already exists."
ADMIN_PHONE_TAKEN = "This number is already linked to an account."


class AdminSignupClosed(Exception):
    message = ADMIN_SIGNUP_OFF


class LoginFailed(Exception):
    message = BAD_LOGIN


# ---- Registration and sign-in ---------------------------------------------------------


@dataclass
class Registration:
    first_name: str
    last_name: str
    email: str  # lowercase
    phone: str  # 2547XXXXXXXX
    password: str
    marketing_opt_in: bool = False


def _taken_errors(email: str, phone: str, exclude: User | None, email_msg: str, phone_msg: str) -> dict:
    others = User.objects.exclude(pk=exclude.pk) if exclude else User.objects.all()
    errors = {}
    if email and others.filter(email__iexact=email).exists():
        errors["email"] = [email_msg]
    if phone and others.filter(phone=phone).exists():
        errors["phone"] = [phone_msg]
    return errors


def _create_account(data: Registration, email_msg: str, phone_msg: str, **extra) -> User:
    errors = _taken_errors(data.email, data.phone, None, email_msg, phone_msg)
    if errors:
        raise ValidationError(errors)
    problem = first_password_problem(data.password)
    if problem:
        raise ValidationError({"password": [problem]})
    try:
        with transaction.atomic():
            user = User.objects.create_user(
                email=data.email,
                phone=data.phone,
                password=data.password,
                first_name=data.first_name,
                last_name=data.last_name,
                marketing_opt_in=data.marketing_opt_in,
                **extra,
            )
    except IntegrityError:
        # Someone registered the same email or number a moment ago
        raise ValidationError(
            _taken_errors(data.email, data.phone, None, email_msg, phone_msg) or {"email": [email_msg]}
        ) from None
    mark_signed_in(user)
    return user


def register(data: Registration) -> User:
    """A buyer account (the store)."""
    user = _create_account(data, EMAIL_TAKEN, PHONE_TAKEN)
    logger.info("Registered buyer %s (phone %s)", user.public_id, mask(user.phone))
    return user


def check_admin_code(code: str) -> None:
    """The shared admin sign-up code (ADMIN_SIGNUP_CODE). Checked before anything else, so the
    sign-up form can't be used to find out which emails have accounts."""
    expected = settings.ADMIN_SIGNUP_CODE
    if not expected:
        raise AdminSignupClosed
    if not hmac.compare_digest((code or "").strip().encode(), expected.encode()):
        raise ValidationError({"signup_code": [WRONG_ADMIN_CODE]})


def register_admin(data: Registration, code: str) -> User:
    """A staff account for the /admin back office. Admin and buyer accounts are separate:
    an email or number already used by either kind can't be reused."""
    check_admin_code(code)
    user = _create_account(data, ADMIN_EMAIL_TAKEN, ADMIN_PHONE_TAKEN, is_staff=True, staff_role="admin")
    logger.warning("New admin account %s created with the sign-up code", user.public_id)
    return user


def find_by_identifier(identifier: str) -> User | None:
    """An email (any case) or a Kenyan mobile number in any accepted format."""
    value = (identifier or "").strip()
    if not value:
        return None
    phone = normalize_phone(value)
    if phone:
        return User.objects.filter(phone=phone).first()
    return User.objects.filter(email__iexact=value).first()


def authenticate(identifier: str, password: str, kind: Kind = BUYER) -> User:
    """Buyers sign in to the store and admins to /admin; the wrong kind fails like a wrong password."""
    user = find_by_identifier(identifier)
    if user is None:
        User().set_password(password or "")  # same work as a real check, so timing doesn't reveal accounts
        raise LoginFailed
    if not user.check_password(password or "") or not user.is_active or kind_of(user) != kind:
        raise LoginFailed
    mark_signed_in(user)
    return user


def mark_signed_in(user: User) -> None:
    user.last_login = timezone.now()
    user.save(update_fields=["last_login"])


def record_admin_sign_in(user: User, request) -> None:
    """Sign-in history for Staff & roles."""
    from ipaddress import ip_address

    from rest_framework.throttling import BaseThrottle

    from .models import AdminSignIn

    ip = BaseThrottle().get_ident(request)  # honours NUM_PROXIES, like the throttles
    try:
        ip_address(ip)
    except ValueError:
        ip = None
    AdminSignIn.objects.create(user=user, ip=ip, device=request.META.get("HTTP_USER_AGENT", "")[:200])


# ---- Profile and password ---------------------------------------------------------------


def update_profile(user: User, **fields) -> User:
    """fields: any of first_name, last_name, email (lowercase), phone (2547…)."""
    errors = _taken_errors(fields.get("email", ""), fields.get("phone", ""), user, EMAIL_IN_USE, PHONE_IN_USE)
    if errors:
        raise ValidationError(errors)
    for name, value in fields.items():
        setattr(user, name, value)
    try:
        with transaction.atomic():
            user.save(update_fields=[*fields, "updated_at"])
    except IntegrityError:
        raise ValidationError(
            _taken_errors(fields.get("email", ""), fields.get("phone", ""), user, EMAIL_IN_USE, PHONE_IN_USE)
            or {"email": [EMAIL_IN_USE]}
        ) from None
    return user


def change_password(user: User, current: str, new: str) -> None:
    """Signs the user out everywhere; the view issues fresh cookies for this browser."""
    if not user.check_password(current or ""):
        raise ValidationError({"current_password": [WRONG_CURRENT_PASSWORD]})
    problem = first_password_problem(new, user)
    if problem:
        raise ValidationError({"new_password": [problem]})
    if current == new:
        raise ValidationError({"new_password": [SAME_PASSWORD]})
    user.set_password(new)
    user.save(update_fields=["password", "updated_at"])
    revoke_all_sessions(user)


# ---- Password reset ---------------------------------------------------------------------


def reset_link(user: User) -> str:
    token = default_token_generator.make_token(user)
    return f"{settings.FRONTEND_URL.rstrip('/')}/reset-password?uid={user.public_id}&token={token}"


def request_password_reset(email: str) -> None:
    """Same outcome whether or not the account exists, so the API can't be used to find accounts.
    Buyer accounts only: the link opens the store's /reset-password page."""
    user = User.objects.filter(email__iexact=email.strip(), is_active=True, is_staff=False).first()
    if user is None:
        logger.info("Password reset asked for an email with no account")
        return
    from apps.notifications import services as notifications

    notifications.password_reset(user, reset_link(user))


def confirm_password_reset(uid: str, token: str, new_password: str) -> User:
    user = User.objects.filter(public_id=uid, is_active=True, is_staff=False).first()
    if user is None or not default_token_generator.check_token(user, token):
        raise ValidationError({"token": [BAD_RESET_LINK]})
    problem = first_password_problem(new_password, user)
    if problem:
        raise ValidationError({"new_password": [problem]})
    user.set_password(new_password)  # also makes the link unusable: the token includes the password hash
    user.save(update_fields=["password", "updated_at"])
    revoke_all_sessions(user)
    return user


# ---- Addresses --------------------------------------------------------------------------


def _lock_addresses(user: User) -> None:
    """Serialise default-address changes for one buyer (two tabs saving at once)."""
    User.objects.select_for_update().filter(pk=user.pk).first()


@transaction.atomic
def create_address(user: User, make_default: bool = False, **fields) -> Address:
    """The first address is always the default."""
    _lock_addresses(user)
    is_default = make_default or not user.addresses.exists()
    if is_default:
        user.addresses.filter(is_default=True).update(is_default=False)
    return Address.objects.create(user=user, is_default=is_default, **fields)


@transaction.atomic
def update_address(address: Address, make_default: bool = False, **fields) -> Address:
    """Saving with make_default=False never un-defaults an address (there must always be one)."""
    _lock_addresses(address.user)
    for name, value in fields.items():
        setattr(address, name, value)
    if make_default and not address.is_default:
        address.user.addresses.filter(is_default=True).update(is_default=False)
        address.is_default = True
    address.save()
    return address


@transaction.atomic
def delete_address(address: Address) -> None:
    """Deleting the default promotes the oldest remaining address."""
    user = address.user
    _lock_addresses(user)
    was_default = address.is_default
    address.delete()
    if was_default:
        promoted = user.addresses.order_by("created_at", "id").first()
        if promoted:
            promoted.is_default = True
            promoted.save(update_fields=["is_default", "updated_at"])


@transaction.atomic
def set_default_address(address: Address) -> Address:
    _lock_addresses(address.user)
    if not address.is_default:
        address.user.addresses.filter(is_default=True).update(is_default=False)
        address.is_default = True
        address.save(update_fields=["is_default", "updated_at"])
    return address
