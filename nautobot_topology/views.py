"""Views for nautobot_topology."""

# Module aggregates UI and coordinate CRUD.
# pylint: disable=too-many-lines

import time
from functools import reduce

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.contrib.contenttypes.models import ContentType
from django.db.models import Count
from django.db.models.functions import Lower
from django.http import HttpRequest, HttpResponseRedirect, QueryDict
from django.shortcuts import render
from django.views.generic import View
from nautobot.apps.views import (
    BulkImportView,
    ObjectDeleteView,
    ObjectEditView,
    ObjectListView,
    ObjectView,
)
from nautobot.circuits.models import Circuit
from nautobot.core.forms.forms import DynamicFilterFormSet
from nautobot.core.utils.requests import get_filterable_params_from_filter_params
from nautobot.core.views.mixins import ObjectListViewMixin
from nautobot.core.views.utils import check_filter_for_display
from nautobot.dcim.models import (
    Device,
    PowerFeed,
    PowerPanel,
)
from nautobot.extras.models import Role

from nautobot_topology.filters import (
    CircuitCoordinateFilterSet,
    CoordinateFilterSet,
    DeviceFilterSet,
    PowerFeedCoordinateFilterSet,
    PowerPanelCoordinateFilterSet,
)
from nautobot_topology.forms import (
    CircuitCoordinateFilterForm,
    CircuitCoordinatesForm,
    CircuitCoordinatesImportForm,
    CoordinateFilterForm,
    CoordinateGroupsForm,
    CoordinateGroupsImportForm,
    CoordinatesForm,
    CoordinatesImportForm,
    DeviceFilterForm,
    IndividualOptionsForm,
    PowerFeedCoordinateFilterForm,
    PowerFeedCoordinatesForm,
    PowerFeedCoordinatesImportForm,
    PowerPanelCoordinateFilterForm,
    PowerPanelCoordinatesForm,
    PowerPanelCoordinatesImportForm,
)
from nautobot_topology.graph import build_graph, render_graph
from nautobot_topology.models import (
    INDIVIDUAL_OPTIONS_BOOL_DISPLAY_FIELDS,
    CircuitCoordinate,
    Coordinate,
    CoordinateGroup,
    IndividualOptions,
    PowerFeedCoordinate,
    PowerPanelCoordinate,
    RoleImage,
)
from nautobot_topology.tables import (
    CircuitCoordinateTable,
    CoordinateGroupTable,
    CoordinateTable,
    PowerFeedCoordinateTable,
    PowerPanelCoordinateTable,
)
from nautobot_topology.utils import (
    CONF_IMAGE_DIR,
    IMAGE_FILETYPES,
    find_image_url,
    get_model_role,
    image_static_url,
    is_htmx,
    topology_request_flags,
)

_TOPOLOGY_NON_FILTER_PARAMS = (
    frozenset(ObjectListViewMixin.non_filter_params)
    | frozenset(("draw_init", "group"))
    | frozenset(f for f in INDIVIDUAL_OPTIONS_BOOL_DISPLAY_FIELDS if f != "draw_default_layout")
)


def get_topology_filter_display_params(request, queryset):
    """Build filter_params for Nautobot core filter_form_drawer (matches ObjectListView renderer)."""
    fs = DeviceFilterSet(request.GET, queryset)
    raw = get_filterable_params_from_filter_params(request.GET, _TOPOLOGY_NON_FILTER_PARAMS, fs)
    return [check_filter_for_display(fs.filters, name, vals) for name, vals in raw.items()]


def get_topology_dynamic_filter_form():
    """Build a DynamicFilterFormSet for the topology filter drawer."""
    return DynamicFilterFormSet(filterset=DeviceFilterSet())


def filtered_topology_devices_and_options(request, user):
    """Filter the devices that the user may view and load or create IndividualOptions for the user."""
    params = getattr(request, "query_params", request.GET)
    queryset = Device.objects.restrict(user, "view").select_related("device_type", "role")
    queryset = DeviceFilterSet(params, queryset).qs
    individual_options, _ = IndividualOptions.objects.get_or_create(user_id=user.id)
    return queryset, individual_options


def topology_data_from_request(request, queryset, individual_options):
    """Build topology nodes/edges from request query params and a filtered Device queryset."""
    flags = topology_request_flags(request)
    graph = build_graph(queryset, request.user, flags, ignored_types=individual_options.ignore_cable_type)
    return render_graph(graph, flags["group_id"])


class TopologyHomeView(PermissionRequiredMixin, View):
    """Show the topology home page."""

    permission_required = ("dcim.view_location", "dcim.view_device")

    def get(  # pylint: disable=attribute-defined-outside-init,too-many-locals,too-many-branches
        self,
        request,
    ):
        """Render topology home (redirect to saved defaults, or draw canvas from GET filters)."""
        self.filterset = DeviceFilterSet
        self.queryset, individual_options = filtered_topology_devices_and_options(request, request.user)
        self.model = self.queryset.model
        topo_data = None

        if request.GET:
            if (
                "draw_init" not in request.GET
                or "draw_init" in request.GET
                and request.GET["draw_init"].lower() == "true"
            ):
                topo_data = topology_data_from_request(request, self.queryset, individual_options)

        else:
            # No GET-Request in URL. We most likely came here from the navigation menu.
            preselected_device_roles = (
                IndividualOptions.objects.get(id=individual_options.id)
                .preselected_device_roles.all()
                .values_list("id", flat=True)
            )
            preselected_tags = (
                IndividualOptions.objects.get(id=individual_options.id)
                .preselected_tags.all()
                .values_list(Lower("name"), flat=True)
            )

            q = QueryDict(mutable=True)
            q.setlist("role_id", list(preselected_device_roles))
            q.setlist("tag", list(preselected_tags))

            if individual_options.save_coords:
                q["save_coords"] = "on"
            if individual_options.show_unconnected:
                q["show_unconnected"] = "on"
            if individual_options.show_cables:
                q["show_cables"] = "on"
            if individual_options.show_logical_connections:
                q["show_logical_connections"] = "on"
            if individual_options.show_single_cable_logical_conns:
                q["show_single_cable_logical_conns"] = "on"
            if individual_options.show_neighbors:
                q["show_neighbors"] = "on"
            if individual_options.show_circuit:
                q["show_circuit"] = "on"
            if individual_options.show_power:
                q["show_power"] = "on"
            if individual_options.draw_default_layout:
                q["draw_init"] = "true"
            else:
                q["draw_init"] = "false"

            query_string = q.urlencode()
            return HttpResponseRedirect(f"{request.path}?{query_string}")

        if is_htmx(request):
            return render(
                request,
                "nautobot_topology/htmx_topology.html",
                {
                    "filter_form": DeviceFilterForm(request.GET, label_suffix=""),
                    "topology_data": topo_data,
                    "broken_image": find_image_url("role-unknown"),
                    "epoch": int(time.time()),
                    "basepath": settings.FORCE_SCRIPT_NAME or "",
                },
            )

        return render(
            request,
            "nautobot_topology/index.html",
            {
                "filter_form": DeviceFilterForm(request.GET, label_suffix=""),
                "dynamic_filter_form": get_topology_dynamic_filter_form(),
                "filter_params": get_topology_filter_display_params(request, self.queryset),
                "topology_data": topo_data,
                "broken_image": find_image_url("role-unknown"),
                "model": self.model,
                "basepath": settings.FORCE_SCRIPT_NAME or "",
            },
        )


CONFIG = settings.PLUGINS_CONFIG["nautobot_topology"]
ADDITIONAL_ROLES = (PowerPanel, PowerFeed, Circuit)


class TopologyImagesView(PermissionRequiredMixin, View):
    """View for managing role-to-image mappings."""

    permission_required = (
        "dcim.view_location",
        "nautobot_topology.view_roleimage",
        "nautobot_topology.add_roleimage",
        "nautobot_topology.change_roleimage",
    )

    def get(self, request: HttpRequest):
        """List available icons and current RoleImage assignments for the topology UI."""
        # Scan for images in CONF_IMAGE_DIR and its img/ subdirectory
        search_dirs = [CONF_IMAGE_DIR]
        img_subdir = CONF_IMAGE_DIR / "img"
        if img_subdir.is_dir():
            search_dirs.append(img_subdir)

        images = []
        seen = set()
        for search_dir in search_dirs:
            if not search_dir.is_dir():
                continue
            for image in search_dir.iterdir():
                if image.name.lower().endswith(IMAGE_FILETYPES) and image.stem not in seen:
                    images.append({"url": image_static_url(image), "title": image.stem})
                    seen.add(image.stem)

        roles = reduce(
            lambda acc, cur: {
                **acc,
                cur.name: {
                    "id": cur.pk,
                    "name": cur.name,
                    "image": find_image_url(cur.name),
                },
            },
            Role.objects.all(),
            {},
        )

        for additional_role in ADDITIONAL_ROLES:
            cur = get_model_role(additional_role)
            ct = ContentType.objects.get_for_model(additional_role).pk

            roles[cur.name] = {
                "id": f"ct{ct}",
                "name": cur.name,
                "image": find_image_url(cur.name),
            }

        role_images = RoleImage.objects.all()

        for role_image in role_images:
            roles[role_image.model_role.name]["image"] = role_image.get_image_url()

        return render(
            request,
            "nautobot_topology/images.html",
            {
                "roles": sorted(list(roles.values()), key=lambda r: r["name"]),
                "images": images,
                "basepath": settings.FORCE_SCRIPT_NAME or "",
            },
        )


class CircuitCoordinateView(PermissionRequiredMixin, ObjectView):
    """Detail view for a CircuitCoordinate."""

    permission_required = "nautobot_topology.view_coordinate"

    queryset = CircuitCoordinate.objects.all()


class CircuitCoordinateAddView(PermissionRequiredMixin, ObjectEditView):
    """View for creating a CircuitCoordinate."""

    permission_required = "nautobot_topology.add_coordinate"

    queryset = CircuitCoordinate.objects.all()
    model_form = CircuitCoordinatesForm


class CircuitCoordinateBulkImportView(BulkImportView):
    """View for bulk importing CircuitCoordinate objects."""

    queryset = CircuitCoordinate.objects.all()
    model_form = CircuitCoordinatesImportForm


class CircuitCoordinateListView(PermissionRequiredMixin, ObjectListView):
    """List view for CircuitCoordinate objects."""

    permission_required = "nautobot_topology.view_coordinate"

    queryset = CircuitCoordinate.objects.all()
    table = CircuitCoordinateTable
    filterset = CircuitCoordinateFilterSet
    filterset_form = CircuitCoordinateFilterForm


class CircuitCoordinateEditView(PermissionRequiredMixin, ObjectEditView):
    """View for editing a CircuitCoordinate."""

    permission_required = "nautobot_topology.change_coordinate"

    queryset = CircuitCoordinate.objects.all()
    model_form = CircuitCoordinatesForm


class CircuitCoordinateDeleteView(PermissionRequiredMixin, ObjectDeleteView):
    """View for deleting a CircuitCoordinate."""

    permission_required = "nautobot_topology.delete_coordinate"

    queryset = CircuitCoordinate.objects.all()


class PowerPanelCoordinateView(PermissionRequiredMixin, ObjectView):
    """Detail view for a PowerPanelCoordinate."""

    permission_required = "nautobot_topology.view_coordinate"

    queryset = PowerPanelCoordinate.objects.all()


class PowerPanelCoordinateAddView(PermissionRequiredMixin, ObjectEditView):
    """View for creating a PowerPanelCoordinate."""

    permission_required = "nautobot_topology.add_coordinate"

    queryset = PowerPanelCoordinate.objects.all()
    model_form = PowerPanelCoordinatesForm


class PowerPanelCoordinateBulkImportView(BulkImportView):
    """View for bulk importing PowerPanelCoordinate objects."""

    queryset = PowerPanelCoordinate.objects.all()
    model_form = PowerPanelCoordinatesImportForm


class PowerPanelCoordinateListView(PermissionRequiredMixin, ObjectListView):
    """List view for PowerPanelCoordinate objects."""

    permission_required = "nautobot_topology.view_coordinate"

    queryset = PowerPanelCoordinate.objects.all()
    table = PowerPanelCoordinateTable
    filterset = PowerPanelCoordinateFilterSet
    filterset_form = PowerPanelCoordinateFilterForm


class PowerPanelCoordinateEditView(PermissionRequiredMixin, ObjectEditView):
    """View for editing a PowerPanelCoordinate."""

    permission_required = "nautobot_topology.change_coordinate"

    queryset = PowerPanelCoordinate.objects.all()
    model_form = PowerPanelCoordinatesForm


class PowerPanelCoordinateDeleteView(PermissionRequiredMixin, ObjectDeleteView):
    """View for deleting a PowerPanelCoordinate."""

    permission_required = "nautobot_topology.delete_coordinate"

    queryset = PowerPanelCoordinate.objects.all()


class PowerFeedCoordinateView(PermissionRequiredMixin, ObjectView):
    """Detail view for a PowerFeedCoordinate."""

    permission_required = "nautobot_topology.view_coordinate"

    queryset = PowerFeedCoordinate.objects.all()


class PowerFeedCoordinateAddView(PermissionRequiredMixin, ObjectEditView):
    """View for creating a PowerFeedCoordinate."""

    permission_required = "nautobot_topology.add_coordinate"

    queryset = PowerFeedCoordinate.objects.all()
    model_form = PowerFeedCoordinatesForm


class PowerFeedCoordinateBulkImportView(BulkImportView):
    """View for bulk importing PowerFeedCoordinate objects."""

    queryset = PowerFeedCoordinate.objects.all()
    model_form = PowerFeedCoordinatesImportForm


class PowerFeedCoordinateListView(PermissionRequiredMixin, ObjectListView):
    """List view for PowerFeedCoordinate objects."""

    permission_required = "nautobot_topology.view_coordinate"

    queryset = PowerFeedCoordinate.objects.all()
    table = PowerFeedCoordinateTable
    filterset = PowerFeedCoordinateFilterSet
    filterset_form = PowerFeedCoordinateFilterForm


class PowerFeedCoordinateEditView(PermissionRequiredMixin, ObjectEditView):
    """View for editing a PowerFeedCoordinate."""

    permission_required = "nautobot_topology.change_coordinate"

    queryset = PowerFeedCoordinate.objects.all()
    model_form = PowerFeedCoordinatesForm


class PowerFeedCoordinateDeleteView(PermissionRequiredMixin, ObjectDeleteView):
    """View for deleting a PowerFeedCoordinate."""

    permission_required = "nautobot_topology.delete_coordinate"

    queryset = PowerFeedCoordinate.objects.all()


class CoordinateView(PermissionRequiredMixin, ObjectView):
    """Detail view for a Coordinate."""

    permission_required = "nautobot_topology.view_coordinate"

    queryset = Coordinate.objects.all()


class CoordinateAddView(PermissionRequiredMixin, ObjectEditView):
    """View for creating a Coordinate."""

    permission_required = "nautobot_topology.add_coordinate"

    queryset = Coordinate.objects.all()
    model_form = CoordinatesForm


class CoordinateBulkImportView(BulkImportView):
    """View for bulk importing Coordinate objects."""

    queryset = Coordinate.objects.all()
    model_form = CoordinatesImportForm


class CoordinateListView(PermissionRequiredMixin, ObjectListView):
    """List view for Coordinate objects."""

    permission_required = "nautobot_topology.view_coordinate"

    queryset = Coordinate.objects.all()
    table = CoordinateTable
    filterset = CoordinateFilterSet
    filterset_form = CoordinateFilterForm


class CoordinateEditView(PermissionRequiredMixin, ObjectEditView):
    """View for editing a Coordinate."""

    permission_required = "nautobot_topology.change_coordinate"

    queryset = Coordinate.objects.all()
    model_form = CoordinatesForm


class CoordinateDeleteView(PermissionRequiredMixin, ObjectDeleteView):
    """View for deleting a Coordinate."""

    permission_required = "nautobot_topology.delete_coordinate"

    queryset = Coordinate.objects.all()


class CoordinateGroupView(PermissionRequiredMixin, ObjectView):
    """Detail view for a CoordinateGroup."""

    permission_required = "nautobot_topology.view_coordinategroup"

    queryset = CoordinateGroup.objects.all()

    def get_extra_context(self, request, instance):
        """Attach per-type coordinate querysets for the group detail template."""
        return {
            "coordinate_tables": [
                ("Circuit Coordinates", instance.circuitcoordinate_set.all()),
                ("Power Panel Coordinates", instance.powerpanelcoordinate_set.all()),
                ("Power Feed Coordinates", instance.powerfeedcoordinate_set.all()),
                ("Device Coordinates", instance.coordinate_set.all()),
            ],
        }


class CoordinateGroupAddView(PermissionRequiredMixin, ObjectEditView):
    """View for creating a CoordinateGroup."""

    permission_required = "nautobot_topology.add_coordinategroup"

    queryset = CoordinateGroup.objects.all()
    model_form = CoordinateGroupsForm


class CoordinateGroupBulkImportView(BulkImportView):
    """View for bulk importing CoordinateGroup objects."""

    queryset = CoordinateGroup.objects.all()
    model_form = CoordinateGroupsImportForm


class CoordinateGroupListView(PermissionRequiredMixin, ObjectListView):
    """List view for CoordinateGroup objects."""

    permission_required = "nautobot_topology.view_coordinategroup"

    queryset = CoordinateGroup.objects.annotate(devices=Count("coordinate"))
    table = CoordinateGroupTable


class CoordinateGroupEditView(PermissionRequiredMixin, ObjectEditView):
    """View for editing a CoordinateGroup."""

    permission_required = "nautobot_topology.change_coordinategroup"

    queryset = CoordinateGroup.objects.all()
    model_form = CoordinateGroupsForm


class CoordinateGroupDeleteView(PermissionRequiredMixin, ObjectDeleteView):
    """View for deleting a CoordinateGroup."""

    permission_required = "nautobot_topology.delete_coordinategroup"

    queryset = CoordinateGroup.objects.all()


class TopologyIndividualOptionsView(PermissionRequiredMixin, View):
    """View for managing per-user topology display preferences."""

    permission_required = "nautobot_topology.change_individualoptions"

    def post(self, request):
        """Persist topology options from POST."""
        instance = IndividualOptions.objects.get(user_id=request.user.id)
        form = IndividualOptionsForm(request.POST, instance=instance)
        if form.is_valid():
            form.save()
            messages.success(request, "Options have been sucessfully saved")
        else:
            messages.error(request, form.errors)

        return HttpResponseRedirect("./")

    def get(self, request):
        """Render the topology options form."""
        queryset, _ = IndividualOptions.objects.get_or_create(
            user_id=request.user.id,
        )

        form = IndividualOptionsForm(
            initial={
                "user_id": request.user.id,
                "ignore_cable_type": tuple(
                    queryset.ignore_cable_type.translate({ord(i): None for i in "[]'"}).split(", ")
                ),
                "preselected_device_roles": IndividualOptions.objects.get(
                    id=queryset.id
                ).preselected_device_roles.all(),
                "preselected_tags": IndividualOptions.objects.get(id=queryset.id).preselected_tags.all(),
                "save_coords": queryset.save_coords,
                "show_unconnected": queryset.show_unconnected,
                "show_cables": queryset.show_cables,
                "show_logical_connections": queryset.show_logical_connections,
                "show_single_cable_logical_conns": queryset.show_single_cable_logical_conns,
                "show_neighbors": queryset.show_neighbors,
                "show_circuit": queryset.show_circuit,
                "show_power": queryset.show_power,
                "draw_default_layout": queryset.draw_default_layout,
            },
        )

        return render(
            request,
            "nautobot_topology/individual_options.html",
            {
                "form": form,
                "object": queryset,
            },
        )
