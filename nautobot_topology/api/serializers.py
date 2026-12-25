"""REST API serializers for nautobot_topology."""

from nautobot.apps.api import NautobotModelSerializer, TaggedModelSerializerMixin
from nautobot.core.api.serializers import ValidatedModelSerializer
from nautobot.dcim.models import Device

from nautobot_topology.models import (
    INDIVIDUAL_OPTIONS_BOOL_DISPLAY_FIELDS,
    IndividualOptions,
    RoleImage,
    TopologyView,
)


class TopologyDummySerializer(ValidatedModelSerializer):  # pylint: disable=too-many-ancestors
    """Minimal serializer used as a placeholder for topology API endpoints."""

    class Meta:
        """Model metadata."""

        model = Device
        fields = ("id", "name")


class RoleImageSerializer(ValidatedModelSerializer):  # pylint: disable=too-many-ancestors
    """Serializer for RoleImage objects."""

    class Meta:
        """Model metadata."""

        model = RoleImage
        fields = ("content_type", "object_id", "image")


class TopologyViewSerializer(NautobotModelSerializer, TaggedModelSerializerMixin):  # pylint: disable=too-many-ancestors
    """Serializer for TopologyView objects."""

    class Meta:
        """Model metadata."""

        model = TopologyView
        fields = "__all__"


class IndividualOptionsSerializer(ValidatedModelSerializer):  # pylint: disable=too-many-ancestors
    """Serializer for IndividualOptions objects."""

    class Meta:
        """Model metadata."""

        model = IndividualOptions
        fields = ("ignore_cable_type",) + INDIVIDUAL_OPTIONS_BOOL_DISPLAY_FIELDS
