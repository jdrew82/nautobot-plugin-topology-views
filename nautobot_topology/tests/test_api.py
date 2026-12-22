"""Baseline tests for the REST API used by the topology page."""

import xml.etree.ElementTree as ET  # noqa: S405
from pathlib import Path
from unittest import expectedFailure

from django.contrib.contenttypes.models import ContentType
from django.templatetags.static import static
from django.test import override_settings
from django.urls import reverse
from nautobot.circuits.models import Circuit
from nautobot.dcim.models import PowerPanel
from nautobot.extras.models import Role

import nautobot_topology
from nautobot_topology.models import CircuitCoordinate, Coordinate, PowerPanelCoordinate, RoleImage
from nautobot_topology.tests.base import TopologyTestCase, plugin_settings


@override_settings(PLUGINS_CONFIG=plugin_settings(allow_coordinates_saving=True))
class SaveCoordinatesTest(TopologyTestCase):
    """Saving node positions."""

    def setUp(self):
        """Allow the user to change coordinates."""
        super().setUp()
        # The endpoint's queryset is Device, so Nautobot also requires permission to change devices.
        self.add_permissions("nautobot_topology.change_coordinate", "dcim.change_device")

    def save(self, node_id):
        """Save a position in the default group, as the page does after a drag."""
        return self.client.patch(
            "/api/plugins/topology/save-coords/save_coords/",
            {"node_id": node_id, "x": 10, "y": 20, "group": "default"},
            content_type="application/json",
        )

    @expectedFailure  # Device ids are only accepted when numeric, but Nautobot uses UUIDs.
    def test_save_device(self):
        """A device position is saved."""
        device = self.demo_device("nyc-dc1-spine-1")
        self.assertHttpStatus(self.save(str(device.pk)), 200)
        coordinate = Coordinate.objects.get(device=device, group__name="default")
        self.assertEqual((coordinate.x, coordinate.y), (10, 20))

    def test_save_power_panel(self):
        """A prefixed node id saves to the matching model."""
        panel = PowerPanel.objects.create(location=self.nyc, name="Panel 1")
        self.assertHttpStatus(self.save(f"p{panel.pk}"), 200)
        coordinate = PowerPanelCoordinate.objects.get(device=panel, group__name="default")
        self.assertEqual((coordinate.x, coordinate.y), (10, 20))

    @expectedFailure  # Saving builds a new instance with the old primary key, which Django inserts.
    def test_save_again(self):
        """Moving a node that already has a saved position updates it."""
        panel = PowerPanel.objects.create(location=self.nyc, name="Panel 1")
        for _ in range(2):
            self.assertHttpStatus(self.save(f"p{panel.pk}"), 200)
        self.assertEqual(PowerPanelCoordinate.objects.filter(device=panel).count(), 1)

    @expectedFailure  # lstrip("c") also removes any leading "c" characters of the UUID.
    def test_save_circuit_with_uuid_starting_with_c(self):
        """A circuit position is saved whatever the circuit's UUID starts with."""
        demo = Circuit.objects.first()
        circuit = Circuit.objects.create(
            pk="cccccccc-0000-4000-8000-000000000001",
            cid="C-1",
            provider=demo.provider,
            circuit_type=demo.circuit_type,
            status=demo.status,
        )
        self.save(f"c{circuit.pk}")
        self.assertTrue(CircuitCoordinate.objects.filter(device=circuit).exists())

    @override_settings(PLUGINS_CONFIG=plugin_settings(allow_coordinates_saving=False))
    def test_saving_disabled(self):
        """Nothing is saved when the app's setting forbids it."""
        panel = PowerPanel.objects.create(location=self.nyc, name="Panel 1")
        self.assertHttpStatus(self.save(f"p{panel.pk}"), 500)
        self.assertFalse(PowerPanelCoordinate.objects.exists())


# The export reads icons from STATIC_ROOT, which is empty until collectstatic runs.
@override_settings(STATIC_ROOT=str(Path(nautobot_topology.__file__).parent / "static"))
class ExportTest(TopologyTestCase):
    """Export to draw.io."""

    url = "/api/plugins/topology/xml-export/"

    def test_export(self):
        """The export is valid XML that names every device."""
        response = self.client.get(self.url, {"show_cables": "on"})
        self.assertHttpStatus(response, 200)
        ET.fromstring(response.content)  # noqa: S314
        for name in ("nyc-dc1-spine-1", "lax-dc1-leaf-4"):
            self.assertContains(response, name)

    def test_export_requires_parameters(self):
        """A request without parameters is rejected."""
        self.assertHttpStatus(self.client.get(self.url), 400)


class RoleImageTest(TopologyTestCase):
    """Choosing icons per role."""

    url = "/api/plugins/topology/images/save/"

    def setUp(self):
        """Allow the user to manage role images."""
        super().setUp()
        self.add_permissions("nautobot_topology.add_roleimage", "nautobot_topology.change_roleimage")
        self.image = static("nautobot_topology/img/router.svg")

    @expectedFailure  # Role ids are only accepted when numeric, but Nautobot uses UUIDs.
    def test_save_role_image(self):
        """An icon chosen for a device role is stored."""
        role = Role.objects.get(name="Spine")
        self.client.post(self.url, {str(role.pk): self.image}, content_type="application/json")
        self.assertTrue(RoleImage.objects.filter(object_id=role.pk).exists())

    def test_save_content_type_image(self):
        """An icon chosen for a non-device object type is stored."""
        circuit_ct = ContentType.objects.get_for_model(Circuit)
        response = self.client.post(self.url, {f"ct{circuit_ct.pk}": self.image}, content_type="application/json")
        self.assertHttpStatus(response, 200)
        self.assertTrue(RoleImage.objects.filter(content_type=circuit_ct).exists())


class ApiUrlTest(TopologyTestCase):
    """The URLs that the JavaScript bundles call."""

    def test_urls_match_bundles(self):
        """The compiled JavaScript calls API paths that exist."""
        self.assertEqual(reverse("plugins:nautobot_topology:home"), "/plugins/topology/topology/")
        for bundle, path in (
            ("app.js", "save-coords/save_coords/"),
            ("app.js", "xml-export/"),
            ("images.js", "images/save/"),
        ):
            with self.subTest(path=path):
                source = self.bundle(bundle)
                self.assertIn(f"api/plugins/topology/{path}", source)
                self.assertNotEqual(self.client.options(f"/api/plugins/topology/{path}").status_code, 404)

    @staticmethod
    def bundle(name):
        """Return the contents of a compiled JavaScript bundle."""
        from django.contrib.staticfiles.finders import find  # pylint: disable=import-outside-toplevel

        with open(find(f"nautobot_topology/js/{name}"), encoding="utf-8") as handle:
            return handle.read()
