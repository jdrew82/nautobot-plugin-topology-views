"""Django models for nautobot_topology."""

from pathlib import Path

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import models
from django.http import QueryDict
from django.urls import reverse
from nautobot.apps.models import BaseModel, PrimaryModel, extras_features

from nautobot_topology.utils import (
    CONF_IMAGE_DIR,
    IMAGE_DIR,
    find_image_url,
    get_model_role,
    image_static_url,
)


class RoleImage(BaseModel):
    """Mapping of a role or content type to a custom topology icon image."""

    class Meta:
        """Model metadata."""

        indexes = [
            models.Index(fields=["content_type", "object_id"]),
        ]

    objects: "models.Manager[RoleImage]"

    image = models.CharField("Path within the Nautobot static directory", max_length=255)

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.UUIDField(null=True, blank=True)
    model_role = GenericForeignKey(ct_field="content_type", fk_field="object_id")

    def __str__(self):
        """Return role and image path for display."""
        return f"{self.role_name} - {self.image}"

    @property
    def role_name(self):
        """Return the name of the role, or of the object type if the image is not for a role."""
        return self.model_role.name if self.object_id else get_model_role(self.content_type.model_class()).name

    def get_image(self) -> Path:
        """Return the absolute filesystem path to the icon image.

        Raises:
            ValueError: If the file does not exist.
        """
        path = Path(settings.STATIC_ROOT) / self.image

        if not path.exists():
            raise ValueError(f"{self.role_name} path '{path}' does not exists")

        return path

    def get_default_image(self, image_dir: Path = CONF_IMAGE_DIR):
        """Return a default image URL when the configured path is missing.

        Searches ``image_dir`` for a file matching the role name (any extension),
        then tries ``role-unknown``. Fallback is
        ``STATIC_ROOT/nautobot_topology/img/role-unknown.png``.
        """
        if url := find_image_url(self.role_name, image_dir):
            return url

        # fallback to default role unknown image
        return image_static_url(IMAGE_DIR / "role-unknown.png")

    def get_image_url(self, image_dir: Path = CONF_IMAGE_DIR) -> str:
        """Return static URL for the configured image, or a default role image."""
        try:
            path = self.get_image()
        except ValueError:
            return self.get_default_image(image_dir)
        # Never pass a leading "/" to static(); it breaks finders (SuspiciousFileOperation).
        return image_static_url(path)


DEFAULT_VIEW_NAME = "default"


@extras_features("custom_links", "custom_validators", "export_templates", "graphql", "webhooks")
class TopologyView(PrimaryModel):  # pylint: disable=too-many-ancestors
    """A saved topology: which devices and layers it shows, and where its nodes are placed.

    The view named "default" holds the positions of topologies that are opened without a view.
    """

    name = models.CharField(max_length=100, unique=True)
    description = models.CharField(max_length=255, blank=True)
    query = models.TextField(
        "Filters and layers",
        blank=True,
        help_text="The part after the question mark in the address of the topology page, "
        "for example: location=NYC-DC1&show_cables=on",
    )
    positions = models.JSONField(
        default=dict,
        blank=True,
        help_text='Position of each node, for example: {"dcim.device:<UUID>": [120, -40]}',
    )

    # Parameters that do not describe what a view shows.
    NON_VIEW_PARAMETERS = frozenset(("draw_init", "view"))

    class Meta:
        """Model metadata."""

        ordering = ["name"]

    def __str__(self):
        """Return the name of the view."""
        return self.name

    @classmethod
    def clean_query(cls, value):
        """Return the relevant parameters of a query string or of a whole topology page address."""
        parameters = QueryDict(value.strip().rpartition("?")[2], mutable=True)
        for name, values in list(parameters.lists()):
            if name in cls.NON_VIEW_PARAMETERS or not any(values):
                del parameters[name]
        return parameters.urlencode()

    def clean(self):
        """Normalize the query and check the format of the positions."""
        super().clean()
        self.query = self.clean_query(self.query)
        # Compare types exactly, because True and False are integers too.
        valid = isinstance(self.positions, dict) and all(
            isinstance(position, list) and [type(value) for value in position] == [int, int]
            for position in self.positions.values()
        )
        if not valid:
            raise ValidationError({"positions": "Enter an object that maps node ids to [x, y] pairs of integers."})

    @property
    def saved_positions(self):
        """Return the number of nodes that have a saved position."""
        return len(self.positions)

    def get_topology_url(self):
        """Return the address that opens the view on the topology page."""
        return f"{reverse('plugins:nautobot_topology:home')}?view={self.pk}"


INDIVIDUAL_OPTIONS_BOOL_DISPLAY_FIELDS = (
    "save_coords",
    "show_unconnected",
    "show_cables",
    "show_logical_connections",
    "show_single_cable_logical_conns",
    "show_neighbors",
    "show_circuit",
    "show_power",
    "draw_default_layout",
)


class IndividualOptions(BaseModel):
    """Per-user display preferences for the topology view."""

    CHOICES = (
        ("interface", "interface"),
        ("front port", "front port"),
        ("rear port", "rear port"),
        ("power outlet", "power outlet"),
        ("power port", "power port"),
        ("console port", "console port"),
        ("console server port", "console server port"),
    )

    user_id = models.UUIDField(null=True, unique=True)
    ignore_cable_type = models.CharField(
        max_length=255,
        blank=True,
    )
    preselected_device_roles = models.ManyToManyField(
        to="extras.Role",
        related_name="+",
        blank=True,
        db_table="nautobot_topology_individualoptions_preselected_device",
    )
    preselected_tags = models.ManyToManyField(
        to="extras.Tag",
        related_name="+",
        blank=True,
        db_table="nautobot_topology_individualoptions_preselected_tag",
    )
    save_coords = models.BooleanField(default=False)
    show_unconnected = models.BooleanField(default=False)
    show_cables = models.BooleanField(default=False)
    show_logical_connections = models.BooleanField(default=False)
    show_single_cable_logical_conns = models.BooleanField(default=False)
    show_neighbors = models.BooleanField(default=False)
    show_circuit = models.BooleanField(default=False)
    show_power = models.BooleanField(default=False)
    draw_default_layout = models.BooleanField(default=False)

    def __str__(self):
        """Return the stored user id as text."""
        return f"{self.user_id}"
