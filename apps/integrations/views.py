from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers
from rest_framework.response import Response

from apps.accounts.admin_api import AdminAPIView

from . import config
from .registry import GROUPS, KEYS, problem

UNKNOWN = "There's no setting with that name."


def _mask(value: str) -> str:
    return f"••••{value[-4:]}" if len(value) > 8 else "••••"


def _state():
    saved = config.saved()
    groups = []
    for g in GROUPS:
        fields = []
        for k in g.keys:
            value = config.get(k.name)
            unreadable = k.name in saved and saved[k.name] is None
            fields.append({
                "key": k.name, "label": k.label, "kind": k.kind, "hint": k.hint,
                "choices": [{"value": v, "label": label} for v, label in k.choices],
                # Secrets never leave the server: only whether one is set and its last characters
                "value": "" if k.kind == "secret" else value,
                "masked": _mask(value) if k.kind == "secret" and value else "",
                "source": config.source(k.name, saved),
                "unreadable": unreadable,
            })  # fmt: skip
        groups.append({"id": g.id, "label": g.label, "description": g.description, "fields": fields})
    return {"groups": groups}


class ChangeSerializer(serializers.Serializer):
    key = serializers.CharField()
    value = serializers.CharField(allow_blank=True, allow_null=True)  # empty or null: back to the server's .env


class ChangesSerializer(serializers.Serializer):
    """[{key, value}]: key names travel as values, so the API's camelCase conversion leaves them alone."""

    changes = ChangeSerializer(many=True)


def _problems(changes) -> list[dict]:
    found = []
    for c in changes:
        key = KEYS.get(c["key"])
        value = (c["value"] or "").strip()
        message = UNKNOWN if key is None else (problem(key, value) if value else None)
        if message:
            found.append({"key": c["key"], "message": message})
    return found


@extend_schema(tags=["admin settings"])
class IntegrationsView(AdminAPIView):
    """The service keys (SasaPay, Paystack, Resend, Onfon, Google): administrators only. Secrets come back masked."""

    @extend_schema(responses={200: OpenApiResponse(description="{groups: [{id, label, description, fields}]}")})
    def get(self, request):
        return Response(_state())

    @extend_schema(
        request=ChangesSerializer,
        responses={
            200: OpenApiResponse(description="The new state"),
            400: OpenApiResponse(description="{detail, problems: [{key, message}]}"),
        },
    )
    def patch(self, request):
        data = ChangesSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        changes = data.validated_data["changes"]
        if problems := _problems(changes):
            return Response({"detail": "Fix the keys marked below, then save again.", "problems": problems}, status=400)
        config.save({c["key"]: c["value"] for c in changes}, request.user)
        return Response(_state())
