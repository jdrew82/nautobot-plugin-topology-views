"""Shared fixtures for the nautobot_topology tests."""

import copy
import json
from io import StringIO

from django.conf import settings
from django.contrib.contenttypes.models import ContentType
from django.core.management import call_command
from django.urls import reverse
from nautobot.apps.testing import TestCase
from nautobot.dcim.models import Cable, Device, Interface, Location
from nautobot.extras.models import Status


def plugin_settings(**overrides):
    """Return a PLUGINS_CONFIG with this app's settings overridden."""
    config = copy.deepcopy(settings.PLUGINS_CONFIG)
    config["nautobot_topology"].update(overrides)
    return config


def connect(term_a, term_b, **kwargs):
    """Cable two terminations together."""
    return Cable.objects.create(
        termination_a_type=ContentType.objects.get_for_model(term_a),
        termination_a_id=term_a.pk,
        termination_b_type=ContentType.objects.get_for_model(term_b),
        termination_b_id=term_b.pk,
        status=Status.objects.get(name="Connected"),
        **kwargs,
    )


class TopologyTestCase(TestCase):
    """Load the demo topology and read graphs back through the HTTP layer.

    Tests deliberately avoid calling the graph-building functions, so that they still
    apply when those functions are replaced.
    """

    home_url = "plugins:nautobot_topology:home"
    demo_options = ("--no-power",)

    @classmethod
    def setUpTestData(cls):
        """Create the demo sites: 16 devices and 26 interface cables."""
        call_command("populate_topology_demo", *cls.demo_options, stdout=StringIO())
        cls.nyc = Location.objects.get(name="NYC-DC1")
        cls.lax = Location.objects.get(name="LAX-DC1")

    def setUp(self):
        """Log in with permission to view everything that the topology page can show."""
        super().setUp()
        self.add_permissions(
            "circuits.view_circuit",
            "dcim.view_cable",
            "dcim.view_device",
            "dcim.view_interface",
            "dcim.view_location",
            "dcim.view_powerfeed",
            "dcim.view_powerpanel",
        )

    def get_topology(self, **params):
        """Request the topology page and return its graph data."""
        response = self.client.get(reverse(self.home_url), params)
        self.assertHttpStatus(response, 200)
        return self.page_graph(response)

    @staticmethod
    def page_graph(response):
        """Return the graph data embedded in a page, as the browser would read it."""
        content = response.content.decode()
        start = content.index(">", content.index('<script id="topology-data"')) + 1
        return json.loads(content[start : content.index("</script>", start)])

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
