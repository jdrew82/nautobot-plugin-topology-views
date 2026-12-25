"""REST API views for nautobot_topology."""

from typing import Dict
from uuid import UUID

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.http import HttpResponse, JsonResponse
from drf_spectacular.utils import extend_schema
from nautobot.extras.api.views import NautobotModelViewSet
from nautobot.extras.models import Role
from rest_framework.decorators import action
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.viewsets import GenericViewSet, ViewSet

from nautobot_topology.api.serializers import (
    RoleImageSerializer,
    TopologyDummySerializer,
    TopologyViewSerializer,
)
from nautobot_topology.filters import TopologyViewFilterSet
from nautobot_topology.graph import node_id, parse_node_id
from nautobot_topology.models import DEFAULT_VIEW_NAME, RoleImage, TopologyView
from nautobot_topology.utils import export_data_to_xml, get_image_from_url
from nautobot_topology.views import (
    filtered_topology_devices_and_options,
    topology_data_from_request,
)


class CanViewTopology(BasePermission):
    """Requires the same permissions as the topology page."""

    def has_permission(self, request, view):
        """Return whether the user may open the topology."""
        return request.user.has_perms(("dcim.view_location", "dcim.view_device"))


class TopologyViewViewSet(NautobotModelViewSet):  # pylint: disable=too-many-ancestors
    """REST API for saved views."""

    queryset = TopologyView.objects.all()
    serializer_class = TopologyViewSerializer
    filterset_class = TopologyViewFilterSet


class SaveCoordsViewSet(GenericViewSet):
    """API endpoint for saving node positions on the topology canvas."""

    # Nautobot requires permission to change objects of this queryset.
    queryset = TopologyView.objects.all()
    serializer_class = TopologyDummySerializer

    @action(detail=False, methods=["patch"])
    @extend_schema(exclude=True)
    def save_coords(self, request):
        """Save the position of a node in a view, or in the default view if none is given."""
        if not settings.PLUGINS_CONFIG["nautobot_topology"]["allow_coordinates_saving"]:
            return Response({"status": "Saving positions is not allowed."}, status=403)

        ref = parse_node_id(request.data.get("node_id"))
        try:
            position = [round(float(request.data.get(axis))) for axis in ("x", "y")]
            view_pk = UUID(request.data["view"]) if request.data.get("view") else None
        except (AttributeError, OverflowError, TypeError, ValueError):
            ref = None
        if ref is None:
            return Response({"status": "Invalid node, position or view."}, status=400)

        if not ref.model.objects.restrict(request.user, "view").filter(pk=ref.pk).exists():
            return Response({"status": "Node not found."}, status=404)

        with transaction.atomic():
            if view_pk is None:
                view_pk = TopologyView.objects.get_or_create(
                    name=DEFAULT_VIEW_NAME,
                    defaults={"description": "Positions in topologies that are opened without a saved view"},
                )[0].pk
            if not TopologyView.objects.restrict(request.user, "change").filter(pk=view_pk).exists():
                transaction.set_rollback(True)
                return Response({"status": "Saved view not found."}, status=404)
            # The page saves several nodes at once in parallel requests, which must not overwrite each other.
            view = TopologyView.objects.select_for_update().get(pk=view_pk)
            view.positions[node_id(ref)] = position
            # Skip save(), which would log a change with every position whenever a node is moved.
            TopologyView.objects.filter(pk=view_pk).update(positions=view.positions)

        return Response({"status": "Position saved."})


class ExportTopoToXML(ViewSet):
    """API endpoint for exporting the topology diagram to draw.io XML format."""

    permission_classes = (CanViewTopology,)
    serializer_class = TopologyDummySerializer

    def list(self, request):
        """Return draw.io XML for the filtered topology when query params are present."""
        queryset, individual_options = filtered_topology_devices_and_options(request, request.user)

        params = getattr(request, "query_params", request.GET)
        if not params:
            return JsonResponse({"status": "Missing or malformed request parameters"}, status=400)

        topo_data = topology_data_from_request(request, queryset, individual_options)
        xml_data = export_data_to_xml(topo_data).decode("utf-8")

        return HttpResponse(xml_data, content_type="application/xml; charset=utf-8")


@extend_schema(exclude=True)
class TopologyDataViewSet(ViewSet):
    """API endpoint that lets the topology page reload its graph."""

    permission_classes = (CanViewTopology,)
    serializer_class = TopologyDummySerializer

    def list(self, request):
        """Return the same nodes and edges as the topology page with these parameters."""
        queryset, individual_options = filtered_topology_devices_and_options(request, request.user)
        topology = topology_data_from_request(request, queryset, individual_options)
        return Response(topology or {"nodes": [], "edges": [], "view": None})


class SaveRoleImageViewSet(NautobotModelViewSet):  # pylint: disable=too-many-ancestors
    """API endpoint for saving role-to-image mappings."""

    queryset = RoleImage.objects.none()
    serializer_class = RoleImageSerializer
    permission_required = (
        "extras.add_roleimage",
        "extras.change_roleimage",
    )

    @action(detail=False, methods=["post"])
    @extend_schema(exclude=True)
    def save(self, request):
        """Bulk upsert RoleImage rows from a flat role-id / static URL map."""
        if not isinstance(request.data, dict):
            return JsonResponse({"status": "Missing or malformed request body"}, status=400)

        device_roles = {}
        for k, v in request.data.items():
            if v.startswith(settings.STATIC_URL) and not k.startswith("ct"):
                try:
                    device_roles[UUID(k)] = v[len(settings.STATIC_URL) :]
                except ValueError:
                    return JsonResponse({"status": f"Invalid role id: {k}"}, status=400)

        content_type_ids = {}
        for k, v in request.data.items():
            if k.startswith("ct") and k[2:].isdigit() and v.startswith(settings.STATIC_URL):
                content_type_ids[int(k[2:])] = v[len(settings.STATIC_URL) :]

        roles: Dict[UUID, Role] = Role.objects.in_bulk(device_roles.keys())
        content_types: Dict[int, ContentType] = ContentType.objects.in_bulk(content_type_ids.keys())

        if len(roles) != len(device_roles):
            difference = set(device_roles) - set(roles.keys())
            return JsonResponse(
                {"status": f"Got unknown device role ids: {difference}"},
                status=400,
            )

        if len(content_types) != len(content_type_ids):
            difference = set(content_type_ids) - set(content_types.keys())
            return JsonResponse(
                {"status": f"Got unknown content type ids: {difference}"},
                status=400,
            )

        if device_roles:
            device_role_ct = ContentType.objects.get_for_model(Role)

            for role_pk, url in device_roles.items():
                RoleImage.objects.update_or_create(
                    {
                        "content_type_id": device_role_ct.pk,
                        "object_id": role_pk,
                        "image": str(get_image_from_url(url)),
                    },
                    object_id=role_pk,
                )

        for content_type_id, url in content_type_ids.items():
            RoleImage.objects.update_or_create(
                {
                    "content_type_id": content_type_id,
                    "image": str(get_image_from_url(url)),
                },
                content_type_id=content_type_id,
            )

        return JsonResponse({"status": "Ok"})
