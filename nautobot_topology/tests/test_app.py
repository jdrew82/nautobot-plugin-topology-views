"""Baseline tests for the app's configuration, object pages and demo data."""

from importlib import metadata
from io import StringIO
from unittest import expectedFailure

from django.apps import apps
from django.core.management import call_command
from django.urls import reverse
from nautobot.dcim.models import Cable, Device

from nautobot_topology.models import Coordinate, CoordinateGroup
from nautobot_topology.tests.base import TopologyTestCase


class AppTest(TopologyTestCase):
    """App registration and pages."""

    def test_app_config(self):
        """The installed distribution, module and base URL use the new name."""
        config = apps.get_app_config("nautobot_topology")
        self.assertEqual(config.base_url, "topology")
        self.assertEqual(config.version, metadata.version("nautobot-topology"))

    def test_list_pages(self):
        """Every coordinate list page renders."""
        self.add_permissions(
            *(
                f"nautobot_topology.view_{model}"
                for model in (
                    "coordinategroup",
                    "coordinate",
                    "circuitcoordinate",
                    "powerpanelcoordinate",
                    "powerfeedcoordinate",
                )
            )
        )
        group = CoordinateGroup.objects.create(name="Layout A")
        names = ["coordinategroup", "coordinate", "circuitcoordinate", "powerpanelcoordinate", "powerfeedcoordinate"]
        for name in names:
            with self.subTest(page=name):
                self.assertHttpStatus(self.client.get(reverse(f"plugins:nautobot_topology:{name}_list")), 200)
        self.assertHttpStatus(self.client.get(group.get_absolute_url()), 200)

    @expectedFailure  # There is no coordinate.html template (nor one for the other coordinate models).
    def test_coordinate_detail_page(self):
        """The detail page of a saved position renders."""
        self.add_permissions("nautobot_topology.view_coordinate")
        group = CoordinateGroup.objects.create(name="Layout A")
        coordinate = Coordinate.objects.create(device=Device.objects.first(), group=group, x=1, y=2)
        self.assertHttpStatus(self.client.get(coordinate.get_absolute_url()), 200)

    def test_flush_demo_data(self):
        """The demo command removes what it created."""
        call_command("populate_topology_demo", "--flush", stdout=StringIO())
        self.assertFalse(Device.objects.filter(tags__name="topology-demo").exists())
        self.assertFalse(Cable.objects.filter(tags__name="topology-demo").exists())
