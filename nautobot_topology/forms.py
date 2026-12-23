"""Forms for nautobot_topology."""

from django import forms
from django.conf import settings
from django.utils.translation import gettext as _
from nautobot.apps.forms import (
    BootstrapMixin,
    DynamicModelChoiceField,
    NautobotBulkEditForm,
    NautobotModelForm,
    TagsBulkEditFormMixin,
)
from nautobot.core.forms import BOOLEAN_WITH_BLANK_CHOICES
from nautobot.core.forms.fields import DynamicModelMultipleChoiceField, TagFilterField
from nautobot.dcim.choices import DeviceStatusChoices
from nautobot.dcim.models import (
    Device,
    DeviceType,
    Interface,
    InterfaceTemplate,
    Location,
    Manufacturer,
    Platform,
    Rack,
)
from nautobot.extras.forms.base import NautobotFilterForm
from nautobot.extras.models import Role, Status
from nautobot.tenancy.forms import TenancyFilterForm

from nautobot_topology.graph.optional import HAS_BGP_MODELS
from nautobot_topology.models import INDIVIDUAL_OPTIONS_BOOL_DISPLAY_FIELDS, IndividualOptions, TopologyView


class OptionalLayersMixin:  # pylint: disable=too-few-public-methods
    """Leaves out the options of layers whose app is not installed."""

    def __init__(self, *args, **kwargs):
        """Remove the fields."""
        super().__init__(*args, **kwargs)
        if not HAS_BGP_MODELS:
            self.fields.pop("show_bgp", None)


class DeviceFilterForm(OptionalLayersMixin, TenancyFilterForm, NautobotFilterForm):  # pylint: disable=too-many-ancestors
    """Filter-only form for topology device query params (not a Device ModelForm)."""

    model = Device

    # default_renderer = forms.renderers.DjangoTemplates()
    # fieldsets = (
    #     (None, ("q", "filter_id", "tag")),
    #     (
    #         _("Options"),
    #         (
    #             "view",
    #             "save_coords",
    #             "show_unconnected",
    #             "show_cables",
    #             "show_logical_connections",
    #             "show_single_cable_logical_conns",
    #             "show_neighbors",
    #             "show_circuit",
    #             "show_power",
    #             "show_bgp",
    #         ),
    #     ),
    #     (_("Device"), ("id",)),
    #     (_("Location"), ("location_id", "rack_id")),
    #     (_("Operation"), ("status", "role_id", "serial", "asset_tag", "mac_address")),
    #     (_("Hardware"), ("manufacturer_id", "device_type_id", "platform_id")),
    #     (_("Tenant"), ("tenant_group_id", "tenant_id")),
    #     (
    #         _("Components"),
    #         (
    #             "console_ports",
    #             "console_server_ports",
    #             "power_ports",
    #             "power_outlets",
    #             "interfaces",
    #             "pass_through_ports",
    #         ),
    #     ),
    #     (
    #         _("Miscellaneous"),
    #         (
    #             "has_primary_ip",
    #             "has_oob_ip",
    #             "virtual_chassis_member",
    #             "config_template_id",
    #             "local_context_data",
    #         ),
    #     ),
    # )
    view = DynamicModelChoiceField(
        queryset=TopologyView.objects.all(),
        required=False,
        label=_("Saved view"),
        help_text=_("Places the nodes as in this view."),
    )
    topology_include = DynamicModelMultipleChoiceField(
        queryset=Device.objects.all(),
        required=False,
        label=_("Also show"),
        help_text=_("Devices to show in addition to those that match the filters."),
    )
    id = DynamicModelMultipleChoiceField(
        queryset=Device.objects.all(),
        required=False,
        label=_("Device"),
        query_params={
            "location_id": "$location_id",
            "role_id": "$role_id",
        },
    )
    location_id = DynamicModelMultipleChoiceField(
        queryset=Location.objects.all(),
        required=False,
        query_params={},
        label=_("Location"),
    )
    rack_id = DynamicModelMultipleChoiceField(
        queryset=Rack.objects.all(),
        required=False,
        query_params={
            "location_id": "$location_id",
        },
        label=_("Rack"),
    )
    status = forms.MultipleChoiceField(choices=DeviceStatusChoices, required=False, label=_("Device Status"))
    role_id = DynamicModelMultipleChoiceField(queryset=Role.objects.all(), required=False, label=_("Role"))
    serial = forms.CharField(label=_("Serial"), required=False)
    asset_tag = forms.CharField(label=_("Asset tag"), required=False)
    mac_address = forms.CharField(required=False, label=_("MAC address"))
    manufacturer_id = DynamicModelMultipleChoiceField(
        queryset=Manufacturer.objects.all(), required=False, label=_("Manufacturer")
    )
    device_type_id = DynamicModelMultipleChoiceField(
        queryset=DeviceType.objects.all(),
        required=False,
        query_params={"manufacturer_id": "$manufacturer_id"},
        label=_("Model"),
    )
    platform_id = DynamicModelMultipleChoiceField(
        queryset=Platform.objects.all(), required=False, null_option="None", label=_("Platform")
    )
    console_ports = forms.NullBooleanField(
        required=False, label=_("Has console ports"), widget=forms.Select(choices=BOOLEAN_WITH_BLANK_CHOICES)
    )
    console_server_ports = forms.NullBooleanField(
        required=False, label=_("Has console server ports"), widget=forms.Select(choices=BOOLEAN_WITH_BLANK_CHOICES)
    )
    power_ports = forms.NullBooleanField(
        required=False, label=_("Has power ports"), widget=forms.Select(choices=BOOLEAN_WITH_BLANK_CHOICES)
    )
    power_outlets = forms.NullBooleanField(
        required=False, label=_("Has power outlets"), widget=forms.Select(choices=BOOLEAN_WITH_BLANK_CHOICES)
    )
    interfaces = forms.NullBooleanField(
        required=False, label=_("Has interfaces"), widget=forms.Select(choices=BOOLEAN_WITH_BLANK_CHOICES)
    )
    pass_through_ports = forms.NullBooleanField(
        required=False, label=_("Has pass-through ports"), widget=forms.Select(choices=BOOLEAN_WITH_BLANK_CHOICES)
    )
    has_primary_ip = forms.NullBooleanField(
        required=False, label=_("Has a primary IP"), widget=forms.Select(choices=BOOLEAN_WITH_BLANK_CHOICES)
    )
    has_oob_ip = forms.NullBooleanField(
        required=False, label="Has an OOB IP", widget=forms.Select(choices=BOOLEAN_WITH_BLANK_CHOICES)
    )
    virtual_chassis_member = forms.NullBooleanField(
        required=False, label=_("Virtual chassis member"), widget=forms.Select(choices=BOOLEAN_WITH_BLANK_CHOICES)
    )

    tag = TagFilterField(Device)

    # options
    save_coords = forms.BooleanField(
        label=_("Save Coordinates"),
        required=False,
        disabled=(
            not settings.PLUGINS_CONFIG["nautobot_topology"]["allow_coordinates_saving"]
            or settings.PLUGINS_CONFIG["nautobot_topology"]["always_save_coordinates"]
        ),
        initial=(settings.PLUGINS_CONFIG["nautobot_topology"]["always_save_coordinates"]),
    )
    show_unconnected = forms.BooleanField(label=_("Show Unconnected"), required=False, initial=False)
    show_cables = forms.BooleanField(label=_("Show Cables"), required=False, initial=False)
    show_logical_connections = forms.BooleanField(label=_("Show Logical Connections"), required=False, initial=False)
    show_single_cable_logical_conns = forms.BooleanField(
        label=_("Show redundant Cable and Logical Connection"), required=False, initial=False
    )
    show_neighbors = forms.BooleanField(label=_("Show Neighbors"), required=False, initial=False)
    show_circuit = forms.BooleanField(label=_("Show Circuit Terminations"), required=False, initial=False)
    show_power = forms.BooleanField(label=_("Show Power"), required=False, initial=False)
    show_bgp = forms.BooleanField(label=_("Show BGP Sessions"), required=False, initial=False)


class AddDeviceForm(BootstrapMixin, forms.Form):
    """Fields of the "Add Device" dialog on the topology page.

    The page submits them to Nautobot's REST API. A ``$`` in the query parameters refers to another field.
    """

    FREE_PORT = {"has_cable": False, "kind": "physical"}

    add_device = DynamicModelChoiceField(queryset=Device.objects.all(), required=False, label=_("Device"))
    add_interface = DynamicModelChoiceField(
        queryset=Interface.objects.all(),
        required=False,
        label=_("Its interface"),
        query_params={"device": "$add_device", **FREE_PORT},
    )

    new_name = forms.CharField(max_length=255, required=False, label=_("Name"))
    new_device_type = DynamicModelChoiceField(queryset=DeviceType.objects.all(), required=False, label=_("Device type"))
    new_role = DynamicModelChoiceField(
        queryset=Role.objects.all(), required=False, label=_("Role"), query_params={"content_types": "dcim.device"}
    )
    new_location = DynamicModelChoiceField(
        queryset=Location.objects.all(),
        required=False,
        label=_("Location"),
        query_params={"content_type": "dcim.device"},
    )
    new_status = DynamicModelChoiceField(
        queryset=Status.objects.all(), required=False, label=_("Status"), query_params={"content_types": "dcim.device"}
    )
    new_interface = DynamicModelChoiceField(
        queryset=InterfaceTemplate.objects.all(),
        required=False,
        label=_("Its interface"),
        query_params={"device_type": "$new_device_type"},
    )

    link_device = DynamicModelChoiceField(queryset=Device.objects.all(), required=False, label=_("Connect to device"))
    link_interface = DynamicModelChoiceField(
        queryset=Interface.objects.all(),
        required=False,
        label=_("Interface"),
        query_params={"device": "$link_device", **FREE_PORT},
    )


class TopologyViewForm(NautobotModelForm):  # pylint: disable=too-many-ancestors
    """Form for creating and editing TopologyView objects."""

    copy_positions_from = DynamicModelChoiceField(
        queryset=TopologyView.objects.all(),
        required=False,
        label=_("Copy node positions from"),
        help_text=_("Replaces the positions that are saved in this view."),
    )

    class Meta:
        """Model metadata."""

        model = TopologyView
        # Positions are not meant to be edited by hand.
        fields = (  # pylint: disable=nb-use-fields-all
            "name",
            "description",
            "query",
            "copy_positions_from",
            "tags",
        )
        widgets = {"query": forms.Textarea(attrs={"rows": 3})}

    def save(self, *args, **kwargs):
        """Copy the positions of the chosen view."""
        if source := self.cleaned_data.get("copy_positions_from"):
            self.instance.positions = source.positions
        return super().save(*args, **kwargs)


class TopologyViewBulkEditForm(TagsBulkEditFormMixin, NautobotBulkEditForm):  # pylint: disable=too-many-ancestors
    """Form for editing several TopologyView objects."""

    pk = forms.ModelMultipleChoiceField(queryset=TopologyView.objects.all(), widget=forms.MultipleHiddenInput)
    description = forms.CharField(max_length=255, required=False)

    class Meta:
        """Model metadata."""

        model = TopologyView
        nullable_fields = ["description"]


class TopologyViewFilterForm(NautobotFilterForm):  # pylint: disable=too-many-ancestors
    """Filter form for the TopologyView list."""

    model = TopologyView
    q = forms.CharField(required=False, label=_("Search"))
    name = forms.CharField(required=False)
    tags = TagFilterField(TopologyView)


class IndividualOptionsForm(OptionalLayersMixin, forms.ModelForm):
    """Form for editing per-user topology display preferences."""

    fieldsets = (
        (
            None,
            (
                "user_id",
                "ignore_cable_type",
                "preselected_device_roles",
                "preselected_tags",
            )
            + INDIVIDUAL_OPTIONS_BOOL_DISPLAY_FIELDS,
        ),
    )

    user_id = forms.CharField(widget=forms.HiddenInput())

    ignore_cable_type = forms.MultipleChoiceField(
        label=_("Ignore Termination Types"),
        required=False,
        choices=IndividualOptions.CHOICES,
        help_text=_(
            "Choose Termination Types that you want to be ignored. "
            "If any ignored Termination Type is part of a connection, the "
            "cable is not displayed."
        ),
    )
    preselected_device_roles = DynamicModelMultipleChoiceField(
        label=_("Preselected Device Role"),
        queryset=Role.objects.all(),
        required=False,
        help_text=_("Select Device Roles that you want to have preselected in the filter tab."),
    )
    preselected_tags = forms.ModelMultipleChoiceField(
        label=_("Preselected Tags"),
        queryset=Device.tags.all(),
        required=False,
        help_text=_("Select Tags that you want to have preselected in the filter tab."),
    )
    save_coords = forms.BooleanField(
        label=_("Save Coordinates"),
        required=False,
        initial=False,
        help_text=_(
            "Coordinates of nodes will be saved if dragged to a different "
            "position. This option depends on parameters set in the config file. "
            "It has no effect if 'allow_coordinates_saving' has not been set or "
            " 'always_save_coordinates' has been set."
        ),
    )
    show_unconnected = forms.BooleanField(
        label=_("Show Unconnected"),
        required=False,
        initial=False,
        help_text=_(
            "Draws devices that have no connections or for which no "
            "connection is displayed. This option depends on other parameters "
            "like 'Show Cables' and 'Show Logical Connections'."
        ),
    )
    show_cables = forms.BooleanField(
        label=_("Show Cables"),
        required=False,
        initial=False,
        help_text=_(
            "Displays data and console cables between devices as solid lines "
            "in the color of the cable. Power cables belong to 'Show Power'."
        ),
    )
    show_logical_connections = forms.BooleanField(
        label=_("Show Logical Connections"),
        required=False,
        initial=False,
        help_text=_(
            "Displays connections between devices that are not "
            "directly connected (e.g. via patch panels). These connections "
            "are displayed as yellow dotted lines."
        ),
    )
    show_single_cable_logical_conns = forms.BooleanField(
        label=("Show redundant Cable and Logical Connection"),
        required=False,
        initial=False,
        help_text=_(
            "Shows a logical connection (in addition to a cable), "
            "even if a cable is directly connected. Leaving this option "
            "disabled prevents that redundant display. This option only "
            "has an effect if 'Show Logical Connections' is activated."
        ),
    )
    show_neighbors = forms.BooleanField(
        label=_("Show Neighbors"),
        required=False,
        initial=False,
        help_text=_(
            "Adds neighbors to the filter result set automatically. "
            "Link peers will be added if 'Show Cables' is ticked, far-end "
            "terminations will be added if 'Show Logical Connections' is ticked."
        ),
    )
    show_circuit = forms.BooleanField(
        label=_("Show Circuit Terminations"),
        required=False,
        initial=False,
        help_text=_(
            "Displays connections between circuit terminations. These connections are displayed as blue dashed lines."
        ),
    )
    show_power = forms.BooleanField(
        label=_("Show Power"),
        required=False,
        initial=False,
        help_text=_(
            "Displays how the devices are powered: the cables to their power "
            "ports, and the power feeds and panels back to the source. "
            "Arrows point in the direction of the power flow."
        ),
    )
    show_bgp = forms.BooleanField(
        label=_("Show BGP Sessions"),
        required=False,
        initial=False,
        help_text=_(
            "Displays BGP sessions from the BGP Models app as dashed lines: "
            "purple for eBGP, green for iBGP and gray for disabled sessions."
        ),
    )
    draw_default_layout = forms.BooleanField(
        label=("Draw Default Layout"),
        required=False,
        initial=False,
        help_text=_(
            "Enable this option if you want to draw the topology on "
            "the initial load (when you go to the topology plugin page)."
        ),
    )

    class Meta:
        """Model metadata."""

        model = IndividualOptions
        fields = [
            "user_id",
            "ignore_cable_type",
            "preselected_device_roles",
            "preselected_tags",
            *INDIVIDUAL_OPTIONS_BOOL_DISPLAY_FIELDS,
        ]
