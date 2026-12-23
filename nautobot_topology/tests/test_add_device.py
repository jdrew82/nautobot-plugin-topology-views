"""Tests for adding devices to the topology and for reloading it."""

import json

from django.urls import reverse
from nautobot.dcim.models import Cable, Device, Interface, InterfaceTemplate
from nautobot.extras.models import Status
from nautobot.users.models import ObjectPermission

from nautobot_topology.tests.base import TopologyTestCase


class IncludedDevicesTest(TopologyTestCase):
    """Devices that the "topology_include" parameter adds."""

    def test_added_to_filter(self):
        """An included device is shown although it does not match the filters and has no links to show."""
        leaf = self.demo_device("lax-dc1-leaf-1")
        graph = self.get_topology(location="NYC-DC1", topology_include=leaf.pk)
        self.assertEqual(self.node_names(graph), [leaf.name])
        graph = self.get_topology(location="NYC-DC1", show_unconnected="on", topology_include=leaf.pk)
        self.assertEqual(len(graph["nodes"]), 9)

    def test_links_are_shown(self):
        """The links of an included device are shown too."""
        params = {"name": "nyc-dc1-leaf-1", "show_cables": "on"}
        self.assertEqual(len(self.get_topology(**params)["edges"]), 2)
        graph = self.get_topology(topology_include=self.demo_device("nyc-dc1-leaf-2").pk, **params)
        self.assertEqual(len(graph["edges"]), 4)

    def test_several_and_invalid_ids(self):
        """Several devices can be included. Ids that are invalid or unknown are ignored."""
        ids = [self.demo_device(f"lax-dc1-leaf-{number}").pk for number in (1, 2)]
        ids += ["5", "", "00000000-0000-4000-8000-000000000001"]
        graph = self.get_topology(name="nyc-dc1-leaf-1", topology_include=ids)
        self.assertEqual(self.node_names(graph), ["lax-dc1-leaf-1", "lax-dc1-leaf-2"])

    def test_hidden_device(self):
        """A device that the user may not view cannot be included."""
        ObjectPermission.objects.filter(object_types__model="device", users=self.user).update(
            constraints={"location__name": "NYC-DC1"}
        )
        hidden = self.demo_device("lax-dc1-leaf-1")
        graph = self.get_topology(name="nyc-dc1-leaf-1", show_unconnected="on", topology_include=hidden.pk)
        self.assertEqual(self.node_names(graph), ["nyc-dc1-leaf-1"])

    def test_filter_form_keeps_devices(self):
        """Included devices are listed with the active filters, and stay when the filters are changed."""
        leaf = self.demo_device("lax-dc1-leaf-1")
        response = self.client.get(reverse(self.home_url), {"location": self.nyc.pk, "topology_include": leaf.pk})
        self.assertContains(response, f"Also show: {leaf.name}")
        self.assertContains(response, f'<option value="{leaf.pk}" selected>{leaf.name}</option>', html=True)


class ReloadTest(TopologyTestCase):
    """The endpoint that the page reloads its graph from."""

    url = "/api/plugins/topology/topology-data/"

    def test_same_as_page(self):
        """The endpoint returns the graph of the page with the same parameters."""
        params = {"location": "NYC-DC1", "show_cables": "on"}
        response = self.client.get(self.url, params)
        self.assertHttpStatus(response, 200)
        self.assertEqual(json.loads(response.content), self.get_topology(**params))

    def test_empty(self):
        """A filter without matches gives an empty graph."""
        response = self.client.get(self.url, {"name": "does-not-exist", "show_cables": "on"})
        self.assertEqual(json.loads(response.content), {"nodes": [], "edges": [], "view": None})

    def test_permission_required(self):
        """Users without permission to view devices cannot use the endpoint."""
        ObjectPermission.objects.filter(object_types__model="device").delete()
        self.assertHttpStatus(self.client.get(self.url, {"show_cables": "on"}), 403)


class AddDeviceDialogTest(TopologyTestCase):
    """The dialog that adds devices."""

    def test_offers_what_the_user_may_do(self):
        """Creating devices and cables is only offered with the matching permission."""
        fields = {"dcim.add_device": "id_new_name", "dcim.add_cable": "id_link_interface"}
        content = self.client.get(reverse(self.home_url), {"show_cables": "on"}).content.decode()
        self.assertIn("id_add_device", content)
        for field in fields.values():
            self.assertNotIn(field, content)
        self.add_permissions(*fields)
        content = self.client.get(reverse(self.home_url), {"show_cables": "on"}).content.decode()
        for field in fields.values():
            self.assertIn(field, content)

    def test_rest_api_calls(self):
        """Nautobot's REST API accepts the requests that add-device.js sends."""
        self.add_permissions(
            "dcim.add_device",
            "dcim.add_cable",
            "dcim.view_devicetype",
            "extras.view_role",
            "extras.view_status",
        )
        leaf = self.demo_device("nyc-dc1-leaf-1")
        InterfaceTemplate.objects.create(device_type=leaf.device_type, name="Uplink 1", type="1000base-t")
        device = {
            "name": "new-leaf",
            "device_type": str(leaf.device_type_id),
            "role": str(leaf.role_id),
            "location": str(leaf.location_id),
            "status": str(leaf.status_id),
        }
        response = self.client.post("/api/dcim/devices/", device, content_type="application/json")
        self.assertHttpStatus(response, 201)
        created = Device.objects.get(pk=response.json()["id"])

        params = {"device": created.pk, "name": "Uplink 1", "has_cable": False, "kind": "physical"}
        results = self.client.get("/api/dcim/interfaces/", params).json()["results"]
        self.assertEqual(len(results), 1)

        active = Status.objects.get(name="Active")
        port = Interface.objects.create(device=leaf, name="Free", type="1000base-t", status=active)
        cable = {
            "termination_a_type": "dcim.interface",
            "termination_a_id": results[0]["id"],
            "termination_b_type": "dcim.interface",
            "termination_b_id": str(port.pk),
            "status": {"name": "Connected"},
        }
        response = self.client.post("/api/dcim/cables/", cable, content_type="application/json")
        self.assertHttpStatus(response, 201)
        self.assertTrue(Cable.objects.filter(pk=response.json()["id"]).exists())
        graph = self.get_topology(name="new-leaf", show_cables="on")
        self.assertEqual(self.edge_pairs(graph), [("new-leaf", "nyc-dc1-leaf-1")])
        self.assertEqual(self.client.get("/api/dcim/interfaces/", params).json()["results"], [])
