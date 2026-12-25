"""Baseline tests for the app's configuration and demo data."""

from importlib import metadata
from io import StringIO

from django.apps import apps
from django.core.management import call_command
from nautobot.dcim.models import Cable, Device, PowerFeed, PowerPanel, Rack

from nautobot_topology.tests.base import TopologyTestCase


class AppTest(TopologyTestCase):
    """App registration and demo data."""

    demo_options = ()

    def test_app_config(self):
        """The installed distribution, module and base URL use the new name."""
        config = apps.get_app_config("nautobot_topology")
        self.assertEqual(config.base_url, "topology")
        self.assertEqual(config.version, metadata.version("nautobot-topology"))

    def test_flush_demo_data(self):
        """The demo command removes what it created."""
        call_command("populate_topology_demo", "--flush", stdout=StringIO())
        for model in (Cable, Device, PowerFeed, PowerPanel, Rack):
            self.assertFalse(model.objects.filter(tags__name="topology-demo").exists(), model)
