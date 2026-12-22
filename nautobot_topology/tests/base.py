"""Shared fixtures for the nautobot_topology tests."""

import copy
import json
from io import StringIO

from django.conf import settings
from django.core.management import call_command
from django.urls import reverse
from nautobot.apps.testing import TestCase
from nautobot.dcim.models import Device, Interface, Location


def plugin_settings(**overrides):
    """Return a PLUGINS_CONFIG with this app's settings overridden."""
    config = copy.deepcopy(settings.PLUGINS_CONFIG)
    config["nautobot_topology"].update(overrides)
    return config


class TopologyTestCase(TestCase):
    """Load the demo topology and read graphs back through the HTTP layer.

    Tests deliberately avoid calling the graph-building functions, so that they still
    apply when those functions are replaced.
    """

    home_url = "plugins:nautobot_topology:home"

    @classmethod
    def setUpTestData(cls):
        """Create the demo sites: 16 devices and 26 interface cables."""
        call_command("populate_topology_demo", stdout=StringIO())
        cls.nyc = Location.objects.get(name="NYC-DC1")
        cls.lax = Location.objects.get(name="LAX-DC1")

    def setUp(self):
        """Log in with the permissions the topology page requires."""
        super().setUp()
        self.add_permissions("dcim.view_location", "dcim.view_device")

    def get_topology(self, **params):
        """Request the topology page and return its graph data."""
        response = self.client.get(reverse(self.home_url), params)
        self.assertHttpStatus(response, 200)
        return json.loads(response.context["topology_data"])

    @staticmethod
    def demo_device(name):
        """Return a demo device by name."""
        return Device.objects.get(name=name)

    @staticmethod
    def demo_interface(device_name, name):
        """Return an interface of a demo device."""
        return Interface.objects.get(device__name=device_name, name=name)

    @staticmethod
    def node_names(graph):
        """Return the sorted node names in a graph."""
        return sorted(node["name"] for node in graph["nodes"])

    @staticmethod
    def edge_pairs(graph):
        """Return each edge as an unordered pair of node names, sorted."""
        names = {node["id"]: node["name"] for node in graph["nodes"]}
        return sorted(tuple(sorted((names[edge["from"]], names[edge["to"]]))) for edge in graph["edges"])
