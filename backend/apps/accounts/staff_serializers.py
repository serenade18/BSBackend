from rest_framework import serializers

from .models import AdminSignIn, StaffInvite, StaffRole, User
from .roles import SECTIONS
from .serializers import EmailField, NameField, PasswordField, PhoneField, UserSerializer, _messages

CHOOSE_ROLE = "Choose a role."


class AdminUserSerializer(UserSerializer):
    """The signed-in staff member: the store's User plus their role and the /admin sections it opens."""

    role = serializers.CharField(source="staff_role", read_only=True)
    role_label = serializers.CharField(source="get_staff_role_display", read_only=True)
    sections = serializers.SerializerMethodField()

    class Meta(UserSerializer.Meta):
        fields = [*UserSerializer.Meta.fields, "role", "role_label", "sections"]
        read_only_fields = fields

    def get_sections(self, obj) -> list[str]:
        return SECTIONS.get(obj.staff_role, ["dashboard"])


class StaffMemberSerializer(serializers.ModelSerializer):
    id = serializers.CharField(source="public_id", read_only=True)
    name = serializers.CharField(source="get_full_name", read_only=True)
    role = serializers.CharField(source="staff_role", read_only=True)
    active = serializers.BooleanField(source="is_active", read_only=True)
    joined = serializers.DateTimeField(source="date_joined", read_only=True)
    last_sign_in = serializers.DateTimeField(read_only=True, allow_null=True)

    class Meta:
        model = User
        fields = ["id", "name", "email", "phone", "role", "active", "joined", "last_sign_in"]
        read_only_fields = fields


class StaffInviteSerializer(serializers.ModelSerializer):
    id = serializers.CharField(source="public_id", read_only=True)
    invited_by = serializers.SerializerMethodField()
    sent_at = serializers.DateTimeField(source="updated_at", read_only=True)

    class Meta:
        model = StaffInvite
        fields = ["id", "email", "role", "invited_by", "sent_at", "expires_at"]
        read_only_fields = fields

    def get_invited_by(self, obj) -> str:
        return obj.invited_by.get_full_name() if obj.invited_by else ""


class RoleSerializer(serializers.Serializer):
    id = serializers.CharField()
    label = serializers.CharField()
    sections = serializers.ListField(child=serializers.CharField())


class StaffListSerializer(serializers.Serializer):
    members = StaffMemberSerializer(many=True)
    invites = StaffInviteSerializer(many=True)
    roles = RoleSerializer(many=True)


def role_rows() -> list[dict]:
    return [{"id": r.value, "label": r.label, "sections": SECTIONS[r.value]} for r in StaffRole]


def _role_field(**kwargs):
    return serializers.ChoiceField(
        choices=StaffRole.choices, error_messages={**_messages(CHOOSE_ROLE), "invalid_choice": CHOOSE_ROLE}, **kwargs
    )


class InviteInputSerializer(serializers.Serializer):
    email = EmailField()
    role = _role_field()


class MemberInputSerializer(serializers.Serializer):
    role = _role_field(required=False)
    active = serializers.BooleanField(required=False)


class SignInSerializer(serializers.ModelSerializer):
    user = serializers.CharField(source="user.public_id", read_only=True)
    name = serializers.CharField(source="user.get_full_name", read_only=True)

    class Meta:
        model = AdminSignIn
        fields = ["user", "name", "at", "ip", "device"]
        read_only_fields = fields


class InviteInfoSerializer(serializers.Serializer):
    email = serializers.CharField()
    role = serializers.CharField()
    role_label = serializers.CharField()


class AcceptInviteSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=200, error_messages=_messages("This invitation link isn't complete."))
    first_name = NameField("Enter your first name.")
    last_name = NameField("Enter your last name.")
    phone = PhoneField()
    password = PasswordField()
