"""Views for nautobot_topology."""

import time
from contextlib import suppress
from functools import reduce
from urllib.parse import urlencode
from uuid import UUID

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.db.models.functions import Lower
from django.http import Http404, HttpRequest, HttpResponseRedirect, QueryDict
from django.shortcuts import render
from django.urls import reverse
from django.views.generic import View
from nautobot.apps.ui import Button, ObjectDetailContent, ObjectFieldsPanel, SectionChoices
from nautobot.apps.views import NautobotUIViewSet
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

from nautobot_topology.api.serializers import TopologyViewSerializer
from nautobot_topology.filters import DeviceFilterSet, TopologyViewFilterSet
from nautobot_topology.forms import (
    AddDeviceForm,
    DeviceFilterForm,
    IndividualOptionsForm,
    TopologyViewBulkEditForm,
    TopologyViewFilterForm,
    TopologyViewForm,
)
from nautobot_topology.graph import build_graph, render_graph
from nautobot_topology.models import (
    DEFAULT_VIEW_NAME,
    INDIVIDUAL_OPTIONS_BOOL_DISPLAY_FIELDS,
    IndividualOptions,
    RoleImage,
    TopologyView,
)
from nautobot_topology.tables import TopologyViewTable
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
    | frozenset(("draw_init", "topology_include", "view"))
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


def included_device_ids(request):
    """Return the ids of the devices that were added to the topology by hand. Invalid ids are ignored."""
    params = getattr(request, "query_params", request.GET)
    ids = set()
    for value in params.getlist("topology_include"):
        with suppress(ValueError):
            ids.add(UUID(value))
    return ids


def filtered_topology_devices_and_options(request, user):
    """Filter the devices that the user may view and load or create IndividualOptions for the user."""
    params = getattr(request, "query_params", request.GET)
    viewable = Device.objects.restrict(user, "view").select_related("device_type", "role")
    queryset = DeviceFilterSet(params, viewable).qs
    if included := included_device_ids(request):
        queryset = viewable.filter(Q(pk__in=queryset.order_by().values("pk")) | Q(pk__in=included))
    individual_options, _ = IndividualOptions.objects.get_or_create(user_id=user.id)
    return queryset, individual_options


def requested_topology_view(request):
    """Return the saved view that the request names, or else the default view if it exists."""
    params = getattr(request, "query_params", request.GET)
    if not params.get("view"):
        # Everyone who can open the topology sees the default positions.
        return TopologyView.objects.filter(name=DEFAULT_VIEW_NAME).first()
    try:
        return TopologyView.objects.restrict(request.user, "view").get(pk=params["view"])
    except (TopologyView.DoesNotExist, ValidationError) as error:
        raise Http404("Saved view not found") from error


def topology_data_from_request(request, queryset, individual_options):
    """Build topology nodes/edges from request query params and a filtered Device queryset."""
    flags = topology_request_flags(request)
    graph = build_graph(
        queryset,
        request.user,
        flags,
        ignored_types=individual_options.ignore_cable_type,
        always_shown=included_device_ids(request),
    )
    return render_graph(graph, requested_topology_view(request))


def save_as_view_url(request):
    """Return the address of a form that saves the current topology as a new view."""
    initial = {"query": TopologyView.clean_query(request.GET.urlencode())}
    if source := requested_topology_view(request):
        initial["copy_positions_from"] = source.pk
    return f"{reverse('plugins:nautobot_topology:topologyview_add')}?{urlencode(initial)}"


class TopologyHomeView(PermissionRequiredMixin, View):
    """Show the topology home page."""

    permission_required = ("dcim.view_location", "dcim.view_device")

    def get(  # pylint: disable=attribute-defined-outside-init,too-many-locals,too-many-branches
        self,
        request,
    ):
        """Render topology home (redirect to saved defaults, or draw canvas from GET filters)."""
        if set(request.GET) == {"view"} and request.GET["view"] and (query := requested_topology_view(request).query):
            return HttpResponseRedirect(f"{request.path}?{query}&{request.GET.urlencode()}")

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
                "add_device_form": AddDeviceForm(label_suffix=""),
                "dynamic_filter_form": get_topology_dynamic_filter_form(),
                "filter_params": get_topology_filter_display_params(request, self.queryset),
                "topology_data": topo_data,
                "save_as_view_url": save_as_view_url(request) if topo_data else None,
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
            roles[role_image.role_name]["image"] = role_image.get_image_url()

        return render(
            request,
            "nautobot_topology/images.html",
            {
                "roles": sorted(list(roles.values()), key=lambda r: r["name"]),
                "images": images,
                "basepath": settings.FORCE_SCRIPT_NAME or "",
            },
        )


class TopologyLinkButton(Button):
    """Opens a saved view on the topology page."""

    def get_link(self, context):
        """Return the address of the topology."""
        return context["object"].get_topology_url()


class TopologyViewUIViewSet(NautobotUIViewSet):
    """List, detail and edit pages of saved views."""

    queryset = TopologyView.objects.all()
    serializer_class = TopologyViewSerializer
    table_class = TopologyViewTable
    filterset_class = TopologyViewFilterSet
    filterset_form_class = TopologyViewFilterForm
    form_class = TopologyViewForm
    bulk_update_form_class = TopologyViewBulkEditForm

    object_detail_content = ObjectDetailContent(
        panels=(
            ObjectFieldsPanel(
                section=SectionChoices.LEFT_HALF,
                weight=100,
                fields=("name", "description", "query", "saved_positions"),
            ),
        ),
        extra_buttons=(TopologyLinkButton(label="Open Topology", icon="mdi-graph-outline", weight=100),),
    )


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
