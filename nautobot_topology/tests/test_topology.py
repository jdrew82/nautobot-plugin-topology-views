"""Baseline tests for the graph shown on the topology page."""

import json
from pathlib import Path
from unittest import expectedFailure

from django.contrib.contenttypes.models import ContentType
from django.db.models import F, Value
from django.db.models.functions import Concat
from django.test import override_settings
from django.urls import reverse
from nautobot.circuits.models import Circuit, CircuitTermination, Provider
from nautobot.dcim.models import Cable, Device, FrontPort, Interface, PowerFeed, PowerPanel, PowerPort, RearPort
from nautobot.extras.models import Status
from nautobot.users.models import ObjectPermission

import nautobot_topology
from nautobot_topology.models import Coordinate, CoordinateGroup, IndividualOptions
from nautobot_topology.tests.base import TopologyTestCase


def expected_pairs(*sites):
    """Return the cabled device pairs inside the given demo sites, from the documented design."""
    pairs = []
    for site in sites:
        for spine in (1, 2):
            pairs += [(f"{site}-leaf-{leaf}", f"{site}-spine-{spine}") for leaf in range(1, 5)]
            pairs += [(f"{site}-border-{border}", f"{site}-spine-{spine}") for border in (1, 2)]
    return pairs


WAN_PAIRS = [("lax-dc1-border-1", "nyc-dc1-border-1"), ("lax-dc1-border-2", "nyc-dc1-border-2")]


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


class CableTopologyTest(TopologyTestCase):
    """Cable edges and the device nodes they pull in."""

    def test_all_cables(self):
        """Every device and cable is drawn once."""
        graph = self.get_topology(show_cables="on")
        self.assertEqual(len(graph["nodes"]), 16)
        self.assertEqual(self.edge_pairs(graph), sorted(expected_pairs("nyc-dc1", "lax-dc1") + WAN_PAIRS))
        self.assertEqual(len({edge["id"] for edge in graph["edges"]}), 26)

    def test_location_filter_keeps_far_end_of_cables(self):
        """Filtering to a site also draws the remote devices its cables reach."""
        graph = self.get_topology(show_cables="on", location=self.nyc.pk)
        self.assertEqual(self.edge_pairs(graph), sorted(expected_pairs("nyc-dc1") + WAN_PAIRS))
        self.assertEqual(len(graph["nodes"]), 10)

    def test_edge_attributes(self):
        """An edge carries the cable's color, link and endpoint names."""
        cable = Cable.objects.get(label="WAN: nyc-dc1-border-1 <-> lax-dc1-border-1")
        graph = self.get_topology(show_cables="on")
        edge = next(edge for edge in graph["edges"] if edge.get("href") == cable.get_absolute_url())
        self.assertEqual(edge["color"], "#ff5722")
        self.assertIn("nyc-dc1-border-1 [TenGigE0/0/0/1]", edge["title"])
        self.assertIn("lax-dc1-border-1 [TenGigE0/0/0/1]", edge["title"])

    def test_ignored_cable_type(self):
        """Cable types that the user chose to ignore are left out."""
        IndividualOptions.objects.create(user_id=self.user.pk, ignore_cable_type="interface")
        self.assertEqual(self.get_topology(show_cables="on")["edges"], [])

    @expectedFailure  # Types are matched as "frontport", but the supported list says "front port".
    def test_patch_panel_cables(self):
        """Cables to front ports are drawn."""
        rear = RearPort.objects.create(device=self.demo_device("nyc-dc1-leaf-2"), name="Rear 1", positions=1)
        front = FrontPort.objects.create(device=rear.device, name="Front 1", rear_port=rear, rear_port_position=1)
        cable = connect(self.demo_interface("nyc-dc1-leaf-1", "Ethernet1"), front)
        graph = self.get_topology(show_cables="on")
        self.assertIn(cable.get_absolute_url(), [edge["href"] for edge in graph["edges"]])


class NodeTest(TopologyTestCase):
    """Device nodes and the options that select them."""

    def test_no_layers_selected(self):
        """Without any layer enabled the graph is empty."""
        graph = self.get_topology(location=self.nyc.pk)
        self.assertEqual((graph["nodes"], graph["edges"]), ([], []))

    def test_no_matching_devices(self):
        """A filter that matches no devices gives no graph."""
        self.assertIsNone(self.get_topology(name="does-not-exist", show_cables="on"))

    def test_show_unconnected(self):
        """Unconnected devices are drawn on request, limited to the filter."""
        graph = self.get_topology(location=self.nyc.pk, show_unconnected="on")
        self.assertEqual(
            self.node_names(graph),
            sorted(Device.objects.filter(location=self.nyc).values_list("name", flat=True)),
        )
        self.assertEqual(graph["edges"], [])

    def test_node_attributes(self):
        """A node carries the device's link, details, role color and icon."""
        device = self.demo_device("nyc-dc1-spine-1")
        graph = self.get_topology(name=device.name, show_unconnected="on")
        self.assertEqual(len(graph["nodes"]), 1)
        node = graph["nodes"][0]
        self.assertEqual(node["id"], str(device.pk))
        self.assertEqual(node["href"], device.get_absolute_url())
        self.assertEqual(node["color.border"].lower(), "#2196f3")
        self.assertTrue(node["image"].endswith("nautobot_topology/img/spine.svg"), node["image"])
        for detail in ("Nexus 9504", "Spine", "NYC-DC1", str(device.primary_ip.address)):
            self.assertIn(detail, node["title"])

    def test_saved_coordinates(self):
        """A saved position is used and pins the node; other nodes stay free."""
        group = CoordinateGroup.objects.create(name="Layout A")
        device = self.demo_device("nyc-dc1-spine-1")
        Coordinate.objects.create(device=device, group=group, x=120, y=-40)
        graph = self.get_topology(location=self.nyc.pk, show_unconnected="on", group=group.pk)
        nodes = {node["name"]: node for node in graph["nodes"]}
        pinned = nodes.pop(device.name)
        self.assertEqual((pinned["x"], pinned["y"], pinned["physics"]), (120, -40, False))
        self.assertTrue(all(node["physics"] for node in nodes.values()))


class OtherLayersTest(TopologyTestCase):
    """Logical connection, neighbor, circuit and power layers."""

    def test_logical_connections(self):
        """Each connected interface pair is drawn once."""
        graph = self.get_topology(show_logical_connections="on")
        self.assertEqual(self.edge_pairs(graph), sorted(expected_pairs("nyc-dc1", "lax-dc1") + WAN_PAIRS))

    def test_logical_connections_do_not_repeat_cables(self):
        """Links already drawn as one cable are repeated only on request."""
        params = {"show_logical_connections": "on", "show_cables": "on"}
        self.assertEqual(len(self.get_topology(**params)["edges"]), 26)
        self.assertEqual(len(self.get_topology(show_single_cable_logical_conns="on", **params)["edges"]), 52)

    def test_neighbors(self):
        """Neighbors extend a filtered graph by one hop, with the neighbors' own cables."""
        graph = self.get_topology(name="nyc-dc1-leaf-1", show_cables="on")
        self.assertEqual(self.node_names(graph), ["nyc-dc1-leaf-1", "nyc-dc1-spine-1", "nyc-dc1-spine-2"])
        graph = self.get_topology(name="nyc-dc1-leaf-1", show_cables="on", show_neighbors="on")
        self.assertEqual(self.edge_pairs(graph), sorted(expected_pairs("nyc-dc1")))

    def test_circuits(self):
        """A cabled circuit is drawn as its own node with a dashed edge."""
        circuit = Circuit.objects.get(cid="WAN-NYC-LAX-1")
        termination = CircuitTermination.objects.get(circuit=circuit, term_side="A")
        connect(termination, self.demo_interface("nyc-dc1-border-1", "TenGigE0/0/0/4"))
        graph = self.get_topology(location=self.nyc.pk, show_circuit="on")
        self.assertEqual(self.edge_pairs(graph), [("WAN-NYC-LAX-1", "nyc-dc1-border-1")])
        self.assertTrue(graph["edges"][0]["dashes"])
        self.assertIn(f"c{circuit.pk}", [node["id"] for node in graph["nodes"]])

    @expectedFailure  # Reads PowerFeed.cable_end, which Nautobot does not have, so the page crashes.
    def test_power(self):
        """A power feed cabled to a device is drawn with its panel."""
        active = Status.objects.get(name="Active")
        device = self.demo_device("nyc-dc1-spine-1")
        panel = PowerPanel.objects.create(location=self.nyc, name="Panel 1")
        feed = PowerFeed.objects.create(power_panel=panel, name="Feed 1", status=active)
        connect(feed, PowerPort.objects.create(device=device, name="PSU1"))
        graph = self.get_topology(location=self.nyc.pk, show_power="on")
        self.assertEqual(self.edge_pairs(graph), [("Feed 1", "Panel 1")])


class TopologyPageTest(TopologyTestCase):
    """Behavior of the topology page itself."""

    def test_defaults_redirect(self):
        """Opening the page without parameters applies the user's saved options."""
        IndividualOptions.objects.create(user_id=self.user.pk, show_cables=True, draw_default_layout=True)
        response = self.client.get(reverse(self.home_url))
        self.assertRedirects(
            response, reverse(self.home_url) + "?show_cables=on&draw_init=true", fetch_redirect_response=False
        )

    def test_draw_init_false(self):
        """The page can be opened without drawing a graph."""
        self.assertIsNone(self.get_topology(draw_init="false", show_cables="on"))

    def test_permission_required(self):
        """Users without device permission cannot open the page."""
        ObjectPermission.objects.all().delete()
        self.assertHttpStatus(self.client.get(reverse(self.home_url), {"show_cables": "on"}), 403)

    def test_location_button(self):
        """The Location page links to a topology filtered to that location."""
        response = self.client.get(self.nyc.get_absolute_url())
        self.assertContains(response, f"{reverse(self.home_url)}?location_id={self.nyc.pk}")

    def test_location_button_filter(self):
        """The filter that the Location button uses limits the graph."""
        graph = self.get_topology(location_id=self.nyc.pk, show_unconnected="on")
        self.assertEqual(len(graph["nodes"]), 8)

    def test_script_injection(self):
        """A device name cannot close the script element and inject markup."""
        payload = "</script><img src=x>"
        Device.objects.filter(name="nyc-dc1-leaf-1").update(name=payload)
        for headers in ({}, {"HTTP_HX_REQUEST": "true"}):
            with self.subTest(headers=headers):
                response = self.client.get(reverse(self.home_url), {"show_unconnected": "on"}, **headers)
                self.assertIn(payload, self.node_names(self.page_graph(response)))
                self.assertNotContains(response, payload)

    def test_tooltips_are_escaped(self):
        """Tooltips, which the page inserts as HTML, escape names and other values."""
        payload = "<img src=x onerror=alert(1)>"
        Device.objects.filter(name="nyc-dc1-leaf-1").update(name=payload, serial=payload)
        Interface.objects.filter(device__name=payload).update(name=Concat(Value(payload), F("name")))
        circuit = Circuit.objects.get(cid="WAN-NYC-LAX-1")
        Provider.objects.filter(pk=circuit.provider_id).update(name=payload)
        connect(
            CircuitTermination.objects.get(circuit=circuit, term_side="A"),
            self.demo_interface("nyc-dc1-border-1", "TenGigE0/0/0/4"),
        )
        layers = [{"show_unconnected": "on", "show_circuit": "on"}, {"show_cables": "on"}]
        for params in (*layers, {"show_logical_connections": "on"}):
            with self.subTest(params=params):
                graph = self.get_topology(**params)
                titles = [item["title"] for item in graph["nodes"] + graph["edges"]]
                self.assertTrue(any("&lt;img" in title for title in titles))
                self.assertEqual([title for title in titles if "<img" in title], [])


class ObjectPermissionTest(TopologyTestCase):
    """Objects that the user may not view are left out of every layer."""

    def setUp(self):
        """Limit the user to devices in NYC."""
        super().setUp()
        self.limit(Device, location__name="NYC-DC1")

    def limit(self, model, **constraints):
        """Replace the user's view permission for a model with a constrained one."""
        content_type = ContentType.objects.get_for_model(model)
        ObjectPermission.objects.filter(object_types=content_type, users=self.user).delete()
        permission = ObjectPermission.objects.create(
            name=f"Limited {model.__name__}", actions=["view"], constraints=constraints
        )
        permission.object_types.add(content_type)
        permission.users.add(self.user)

    def assert_hidden(self, text, **params):
        """Assert that neither the page nor the export mentions the text."""
        self.assertNotIn(text, json.dumps(self.get_topology(**params)))
        with override_settings(STATIC_ROOT=str(Path(nautobot_topology.__file__).parent / "static")):
            response = self.client.get("/api/plugins/topology/xml-export/", params)
        self.assertNotContains(response, text)

    def test_devices(self):
        """Only viewable devices are drawn."""
        self.assertEqual(len(self.get_topology(show_unconnected="on")["nodes"]), 8)
        self.assert_hidden("lax-dc1", show_unconnected="on")

    def test_far_end_of_cable(self):
        """Cables that lead to a hidden device are not drawn."""
        graph = self.get_topology(show_cables="on")
        self.assertEqual(self.edge_pairs(graph), sorted(expected_pairs("nyc-dc1")))
        self.assert_hidden("lax-dc1", show_cables="on")

    def test_neighbors_and_logical_connections(self):
        """Neighbors do not bring hidden devices back in."""
        params = {"show_neighbors": "on", "show_logical_connections": "on"}
        graph = self.get_topology(**params)
        self.assertEqual(self.edge_pairs(graph), sorted(expected_pairs("nyc-dc1")))
        self.assert_hidden("lax-dc1", **params)

    def test_cables_need_permission(self):
        """Hidden cables are not drawn, even between viewable devices."""
        self.limit(Cable, color="ff5722")
        self.assertEqual(self.get_topology(show_cables="on")["edges"], [])

    def test_interfaces_need_permission(self):
        """Logical connections need both interfaces to be viewable."""
        self.limit(Interface, device__name="nyc-dc1-spine-1")
        self.assertEqual(self.get_topology(show_logical_connections="on")["edges"], [])

    def test_circuits(self):
        """Hidden circuits, and circuit cables to hidden devices, are not drawn."""
        border = self.demo_interface("lax-dc1-border-1", "TenGigE0/0/0/4")
        connect(CircuitTermination.objects.get(circuit__cid="WAN-NYC-LAX-1", term_side="A"), border)
        self.limit(Circuit, cid="WAN-NYC-LAX-1")
        params = {"show_circuit": "on", "show_unconnected": "on"}
        self.assertIn("WAN-NYC-LAX-1", self.node_names(self.get_topology(**params)))
        self.assert_hidden("WAN-NYC-LAX-2", **params)
        self.assert_hidden("lax-dc1", **params)

    def test_power(self):
        """Hidden power panels and feeds are not drawn."""
        active = Status.objects.get(name="Active")
        for number in (1, 2):
            panel = PowerPanel.objects.create(location=self.nyc, name=f"Panel {number}")
            for letter in "ab":
                PowerFeed.objects.create(power_panel=panel, name=f"Feed {number}{letter}", status=active)
        self.limit(PowerPanel, name="Panel 1")
        self.limit(PowerFeed, name__endswith="a")
        graph = self.get_topology(show_power="on", show_unconnected="on")
        names = [name for name in self.node_names(graph) if name.startswith(("Panel", "Feed"))]
        self.assertEqual(names, ["Feed 1a", "Panel 1"])
