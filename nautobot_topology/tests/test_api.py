"""Baseline tests for the REST API used by the topology page."""

import xml.etree.ElementTree as ET  # noqa: S405
from pathlib import Path

from django.contrib.contenttypes.models import ContentType
from django.templatetags.static import static
from django.test import override_settings
from django.urls import reverse
from nautobot.circuits.models import Circuit
from nautobot.dcim.models import PowerFeed, PowerPanel
from nautobot.extras.models import Role
from nautobot.users.models import ObjectPermission, Token

import nautobot_topology
from nautobot_topology.models import RoleImage, TopologyView
from nautobot_topology.tests.base import TopologyTestCase, plugin_settings


@override_settings(PLUGINS_CONFIG=plugin_settings(allow_coordinates_saving=True))
class SavePositionTest(TopologyTestCase):
    """Saving node positions."""

    def setUp(self):
        """Allow the user to change saved views."""
        super().setUp()
        self.add_permissions("nautobot_topology.change_topologyview")

    def save(self, obj, **data):
        """Save a position, as the page does after a drag."""
        return self.client.patch(
            "/api/plugins/topology/save-coords/save_coords/",
            {"node_id": f"{obj._meta.label_lower}:{obj.pk}", "x": 10, "y": 20, "view": None, **data},
            content_type="application/json",
        )

    def test_every_node_type(self):
        """Positions are saved in the default view, whatever the UUID of the object starts with."""
        demo = Circuit.objects.first()
        circuit = Circuit.objects.create(
            pk="cccccccc-0000-4000-8000-000000000001",
            cid="C-1",
            provider=demo.provider,
            circuit_type=demo.circuit_type,
            status=demo.status,
        )
        panel = PowerPanel.objects.create(location=self.nyc, name="Panel 1")
        feed = PowerFeed.objects.create(power_panel=panel, name="Feed 1", status=demo.status)
        objects = (self.demo_device("nyc-dc1-spine-1"), circuit, panel, feed)
        for obj in objects:
            self.assertHttpStatus(self.save(obj), 200)
        positions = TopologyView.objects.get(name="default").positions
        self.assertEqual(positions, {f"{obj._meta.label_lower}:{obj.pk}": [10, 20] for obj in objects})

    def test_save_again(self):
        """Moving a node again replaces its position and keeps those of other nodes."""
        moved, other = self.demo_device("nyc-dc1-spine-1"), self.demo_device("nyc-dc1-spine-2")
        self.save(other)
        self.save(moved)
        self.assertHttpStatus(self.save(moved, x=-5.6, y=7), 200)
        nodes = {node["name"]: node for node in self.get_topology(show_unconnected="on")["nodes"]}
        self.assertEqual([nodes[moved.name][axis] for axis in "xy"], [-6, 7])
        self.assertEqual([nodes[other.name][axis] for axis in "xy"], [10, 20])

    def test_save_in_view(self):
        """A position is saved in the view that is open, and nowhere else."""
        view = TopologyView.objects.create(name="Layout A")
        self.assertHttpStatus(self.save(self.demo_device("nyc-dc1-spine-1"), view=str(view.pk)), 200)
        view.refresh_from_db()
        self.assertEqual(view.saved_positions, 1)
        self.assertFalse(TopologyView.objects.filter(name="default").exists())

    def test_invalid_requests(self):
        """Malformed requests are rejected."""
        device = self.demo_device("nyc-dc1-spine-1")
        for data in (
            {"node_id": None},
            {"node_id": 5},
            {"node_id": str(device.pk)},
            {"node_id": f"extras.role:{device.role_id}"},
            {"node_id": "dcim.device:5"},
            {"x": None},
            {"y": "left"},
            {"y": "nan"},
            {"y": "inf"},
            {"view": "default"},
            {"view": 5},
        ):
            with self.subTest(data=data):
                self.assertHttpStatus(self.save(device, **data), 400)
        self.assertFalse(TopologyView.objects.exists())

    def test_object_permissions(self):
        """Users cannot save positions of hidden devices, or in views that they may not change."""
        device = self.demo_device("nyc-dc1-spine-1")
        locked = TopologyView.objects.create(name="Locked")
        ObjectPermission.objects.filter(object_types__model="topologyview", users=self.user).update(
            constraints={"name__startswith": "My"}
        )
        self.assertHttpStatus(self.save(device, view=str(locked.pk)), 404)
        self.assertHttpStatus(self.save(device), 404)
        mine = TopologyView.objects.create(name="My view")
        self.assertHttpStatus(self.save(device, view=str(mine.pk)), 200)
        ObjectPermission.objects.filter(object_types__model="device", users=self.user).update(
            constraints={"location__name": "LAX-DC1"}
        )
        self.assertHttpStatus(self.save(device, view=str(mine.pk)), 404)
        self.assertEqual(set(TopologyView.objects.values_list("name", flat=True)), {"Locked", "My view"})

    def test_permission_required(self):
        """Users need permission to change saved views."""
        ObjectPermission.objects.filter(object_types__model="topologyview").delete()
        self.assertHttpStatus(self.save(self.demo_device("nyc-dc1-spine-1")), 403)

    @override_settings(PLUGINS_CONFIG=plugin_settings(allow_coordinates_saving=False))
    def test_saving_disabled(self):
        """Nothing is saved when the app's setting forbids it."""
        self.assertHttpStatus(self.save(self.demo_device("nyc-dc1-spine-1")), 403)
        self.assertFalse(TopologyView.objects.exists())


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


class TokenTest(TopologyTestCase):
    """Access to the topology endpoints without a session."""

    def test_token(self):
        """The endpoints accept API tokens, and refuse users without permission."""
        header = {"HTTP_AUTHORIZATION": f"Token {Token.objects.create(user=self.user).key}"}
        self.client.logout()
        urls = [f"/api/plugins/topology/{name}/?show_cables=on" for name in ("topology-data", "xml-export")]
        with override_settings(STATIC_ROOT=str(Path(nautobot_topology.__file__).parent / "static")):
            for url in urls:
                self.assertHttpStatus(self.client.get(url, **header), 200)
                self.assertHttpStatus(self.client.get(url), 403)
        ObjectPermission.objects.filter(object_types__model="device").delete()
        for url in urls:
            self.assertHttpStatus(self.client.get(url, **header), 403)


class RoleImageTest(TopologyTestCase):
    """Choosing icons per role."""

    url = "/api/plugins/topology/images/save/"

    def setUp(self):
        """Allow the user to manage role images."""
        super().setUp()
        self.add_permissions("nautobot_topology.add_roleimage", "nautobot_topology.change_roleimage")
        self.image = static("nautobot_topology/img/router.svg")

    def test_save_role_image(self):
        """An icon chosen for a device role is stored."""
        role = Role.objects.get(name="Spine")
        self.client.post(self.url, {str(role.pk): self.image}, content_type="application/json")
        self.assertTrue(RoleImage.objects.filter(object_id=role.pk).exists())

    @override_settings(STATIC_ROOT=str(Path(nautobot_topology.__file__).parent / "static"))
    def test_saved_images_are_used(self):
        """Saved icons appear on the topology and on the page where they are chosen."""
        role = Role.objects.get(name="Spine")
        circuit_ct = ContentType.objects.get_for_model(Circuit)
        images = {str(role.pk): self.image, f"ct{circuit_ct.pk}": self.image}
        self.assertHttpStatus(self.client.post(self.url, images, content_type="application/json"), 200)
        graph = self.get_topology(show_unconnected="on", show_circuit="on")
        nodes = {node["name"]: node["image"] for node in graph["nodes"]}
        self.assertEqual(nodes["nyc-dc1-spine-1"], self.image)
        self.assertEqual(nodes["WAN-NYC-LAX-1"], self.image)
        self.assertNotEqual(nodes["nyc-dc1-leaf-1"], self.image)
        self.add_permissions("nautobot_topology.view_roleimage")
        self.assertHttpStatus(self.client.get(reverse("plugins:nautobot_topology:images")), 200)

    def test_unknown_role(self):
        """Ids that are not a role are rejected."""
        for key in ("5", "00000000-0000-4000-8000-000000000001"):
            with self.subTest(key=key):
                response = self.client.post(self.url, {key: self.image}, content_type="application/json")
                self.assertHttpStatus(response, 400)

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
            ("app.js", "topology-data/"),
            ("app.js", "xml-export/"),
            ("images.js", "images/save/"),
        ):
            with self.subTest(path=path):
                source = self.bundle(bundle)
                self.assertIn(f"plugins/topology/{path}", source)
                self.assertNotEqual(self.client.options(f"/api/plugins/topology/{path}").status_code, 404)

    @staticmethod
    def bundle(name):
        """Return the contents of a compiled JavaScript bundle."""
        from django.contrib.staticfiles.finders import find  # pylint: disable=import-outside-toplevel

        with open(find(f"nautobot_topology/js/{name}"), encoding="utf-8") as handle:
            return handle.read()
