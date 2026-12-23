"""Tests for the graph package that need more than the demo topology."""

from unittest import mock, skipUnless

from django.db import connection
from django.test.utils import CaptureQueriesContext
from nautobot.dcim import models as dcim
from nautobot.extras.models import Status
from nautobot.users.models import ObjectPermission

from nautobot_topology.graph import build_graph, cabling, service
from nautobot_topology.graph.base import Edge, Endpoint, NodeRef, Provider
from nautobot_topology.models import IndividualOptions
from nautobot_topology.tests.base import TopologyTestCase, connect


class GraphTest(TopologyTestCase):
    """Cabling variants and the guarantees of the graph service."""

    def new_interface(self, name, **parent):
        """Create an interface on a device or module."""
        active = Status.objects.get(name="Active")
        return dcim.Interface.objects.create(name=name, type="1000base-t", status=active, **parent)

    def extra_pairs(self, before, **params):
        """Return the edges that were not in the graph before."""
        pairs = self.edge_pairs(self.get_topology(**params))
        for pair in before:
            pairs.remove(pair)
        return pairs

    def test_ports_on_modules(self):
        """Cables and paths of an interface on a nested module belong to the module's device."""
        for layer in ("show_cables", "show_logical_connections"):
            with self.subTest(layer=layer):
                before = self.edge_pairs(self.get_topology(**{layer: "on", "name": "nyc-dc1-leaf-1"}))
                active = Status.objects.get(name="Active")
                module_type = dcim.ModuleType.objects.create(
                    manufacturer=dcim.Manufacturer.objects.first(), model=f"Card {layer}"
                )
                parent = {"parent_device": self.demo_device("nyc-dc1-leaf-1")}
                for _ in range(2):
                    bay = dcim.ModuleBay.objects.create(name=f"Bay {layer}", position=layer, **parent)
                    module = dcim.Module.objects.create(module_type=module_type, parent_module_bay=bay, status=active)
                    parent = {"parent_module": module}
                port = self.new_interface(f"Card {layer}", module=module)
                connect(port, self.new_interface(layer, device=self.demo_device("nyc-dc1-leaf-2")))
                params = {layer: "on", "show_neighbors": "on", "name": "nyc-dc1-leaf-1"}
                self.assertIn(("nyc-dc1-leaf-1", "nyc-dc1-leaf-2"), self.extra_pairs(before, **params))

    def test_path_through_patch_panels(self):
        """A path over several cables is one logical connection, shown together with its cables."""
        params = {"show_cables": "on", "show_logical_connections": "on"}
        before = self.edge_pairs(self.get_topology(**params))
        panel = self.demo_device("nyc-dc1-border-1")
        rear = dcim.RearPort.objects.create(device=panel, name="Rear 1", positions=1)
        front = dcim.FrontPort.objects.create(device=panel, name="Front 1", rear_port=rear, rear_port_position=1)
        connect(self.new_interface("Patched", device=self.demo_device("nyc-dc1-leaf-1")), front)
        connect(rear, self.new_interface("Patched", device=self.demo_device("nyc-dc1-leaf-2")))
        self.assertEqual(
            self.extra_pairs(before, **params),
            [
                ("nyc-dc1-border-1", "nyc-dc1-leaf-1"),
                ("nyc-dc1-border-1", "nyc-dc1-leaf-2"),
                ("nyc-dc1-leaf-1", "nyc-dc1-leaf-2"),
            ],
        )

    def test_console_cables_can_be_ignored(self):
        """Console cables are drawn unless the user ignores one of their port types."""
        before = self.edge_pairs(self.get_topology(show_cables="on"))
        connect(
            dcim.ConsolePort.objects.create(device=self.demo_device("nyc-dc1-leaf-1"), name="Con 0"),
            dcim.ConsoleServerPort.objects.create(device=self.demo_device("nyc-dc1-border-1"), name="Line 1"),
        )
        self.assertEqual(self.extra_pairs(before, show_cables="on"), [("nyc-dc1-border-1", "nyc-dc1-leaf-1")])
        IndividualOptions.objects.update_or_create(
            user_id=self.user.pk, defaults={"ignore_cable_type": "['console server port']"}
        )
        self.assertEqual(self.extra_pairs(before, show_cables="on"), [])

    @skipUnless(cabling.HAS_TERMINATION_MODEL, "Breakout cables need Nautobot 3.2")
    def test_breakout_cable(self):
        """Each leg of a breakout cable is an edge, limited to the selected devices."""
        # pylint: disable=no-member
        trunk = self.new_interface("Trunk", device=self.demo_device("nyc-dc1-leaf-1"))
        cable_type = dcim.CableType.objects.create(name="1x4", a_connectors=1, b_connectors=4, total_lanes=4)
        cable = dcim.Cable(cable_type=cable_type, status=Status.objects.get(name="Connected"))
        cable.save()
        cable.add_termination(trunk, "A")
        for leg, name in enumerate(("nyc-dc1-leaf-2", "nyc-dc1-leaf-3", "nyc-dc1-leaf-4"), start=1):
            cable.add_termination(self.new_interface("Leg", device=self.demo_device(name)), "B", connector=leg)

        def legs(**params):
            graph = self.get_topology(**params)
            graph["edges"] = [edge for edge in graph["edges"] if "[Leg]" in edge["title"]]
            return self.edge_pairs(graph)

        every_leg = [("nyc-dc1-leaf-1", f"nyc-dc1-leaf-{number}") for number in (2, 3, 4)]
        self.assertEqual(legs(show_cables="on"), every_leg)
        self.assertEqual(legs(show_logical_connections="on"), every_leg)
        self.assertEqual(legs(show_cables="on", name="nyc-dc1-leaf-2"), every_leg[:1])

    def test_query_count_does_not_grow(self):
        """Drawing more devices does not take more queries."""
        for params in (
            {"show_cables": "on", "show_neighbors": "on"},
            {"show_logical_connections": "on"},
            {"show_unconnected": "on", "show_circuit": "on"},
        ):
            with self.subTest(params=params):
                counts = []
                for extra in ({"name": "nyc-dc1-leaf-1"}, {"name": "nyc-dc1-leaf-1"}, {}):
                    with CaptureQueriesContext(connection) as queries:
                        self.get_topology(**params, **extra)
                    counts.append(len(queries))
                # The first request also fills caches. The filter form adds a few queries of its own.
                self.assertLessEqual(counts[2], counts[1] + 3)

    def test_provider_cannot_reveal_hidden_device(self):
        """The service drops hidden devices even if a provider returns them."""
        shown, hidden = self.demo_device("nyc-dc1-leaf-1"), self.demo_device("lax-dc1-leaf-1")
        ObjectPermission.objects.filter(object_types__model="device", users=self.user).update(
            constraints={"location__name": "NYC-DC1"}
        )

        class CarelessProvider(Provider):
            """Links to a device without checking permissions."""

            flag = "show_careless"

            def neighbors(self):
                """Return the hidden device."""
                return {hidden.pk}

            def collect(self, graph):
                """Add the hidden device and a link to it."""
                graph.add_node(dcim.Device, hidden.pk)
                graph.add_node(dcim.Device, shown.pk)
                ends = (Endpoint(NodeRef(dcim.Device, device.pk)) for device in (shown, hidden))
                graph.add_edge(Edge("careless", *ends))

        flags = dict.fromkeys(("show_unconnected", "show_cables", "show_single_cable_logical_conns"), False)
        flags.update(show_neighbors=True, show_careless=True)
        with mock.patch.object(service, "PROVIDERS", [CarelessProvider]):
            graph = build_graph(dcim.Device.objects.filter(pk=shown.pk), self.user, flags)
        self.assertEqual(list(graph.nodes.values()), [shown])
        self.assertEqual(graph.edges, [])
