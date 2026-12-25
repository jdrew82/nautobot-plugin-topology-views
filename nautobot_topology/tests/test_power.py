"""Tests for the power layer, from the utility to the devices."""

from django.db import connection
from django.test.utils import CaptureQueriesContext
from nautobot.dcim.models import Device, PowerFeed, PowerPanel, PowerPort
from nautobot.extras.models import Status
from nautobot.users.models import ObjectPermission

from nautobot_topology.models import IndividualOptions
from nautobot_topology.tests.base import TopologyTestCase, connect


class PowerTopologyTest(TopologyTestCase):
    """Tracing power in the demo sites."""

    demo_options = ()

    def flow(self, **params):
        """Return the (source, target) pairs of the power layer."""
        graph = self.get_topology(show_power="on", **params)
        names = {node["id"]: node["name"] for node in graph["nodes"]}
        self.assertTrue(all(edge["arrows"] == "to" for edge in graph["edges"]))
        return {(names[edge["from"]], names[edge["to"]]) for edge in graph["edges"]}

    @staticmethod
    def chain(*names):
        """Return the pairs of consecutive names."""
        return set(zip(names, names[1:]))

    def test_facility_ups(self):
        """A device in NYC is traced over a UPS that is a power panel."""
        expected = set()
        for path in "ab":
            expected |= self.chain(
                "nyc-dc1-utility",
                f"utility-to-ats-{path}",
                f"nyc-dc1-ats-{path}",
                f"ats-{path}-to-ups-{path}",
                f"nyc-dc1-ups-{path}",
                f"ups-{path}-to-rpp-{path}",
                f"nyc-dc1-rpp-{path}",
                f"nyc-dc1-rpp-{path}-cb1",
                f"nyc-dc1-rack-1-pdu-{path}",
                "nyc-dc1-spine-1",
            )
            expected |= self.chain("nyc-dc1-generator", f"generator-to-ats-{path}", f"nyc-dc1-ats-{path}")
        self.assertEqual(self.flow(name="nyc-dc1-spine-1"), expected)

    def test_rack_ups(self):
        """A device in LAX is traced over a UPS that is itself a device."""
        expected = set()
        for path in "ab":
            expected |= self.chain(
                "lax-dc1-utility",
                f"utility-to-ats-{path}",
                f"lax-dc1-ats-{path}",
                f"ats-{path}-to-panel-{path}",
                f"lax-dc1-panel-{path}",
                f"lax-dc1-panel-{path}-cb5",
                f"lax-dc1-rack-2-ups-{path}",
                f"lax-dc1-rack-2-pdu-{path}",
                "lax-dc1-spine-2",
            )
            expected |= self.chain("lax-dc1-generator", f"generator-to-ats-{path}", f"lax-dc1-ats-{path}")
        self.assertEqual(self.flow(name="lax-dc1-spine-2"), expected)

    def test_selected_power_device(self):
        """A selected PDU is shown with the devices that it powers, but not their other supply."""
        flow = self.flow(name="nyc-dc1-rack-1-pdu-a")
        powered = {target for source, target in flow if source == "nyc-dc1-rack-1-pdu-a"}
        self.assertEqual(powered, {"nyc-dc1-spine-1", "nyc-dc1-leaf-1", "nyc-dc1-leaf-3", "nyc-dc1-border-1"})
        self.assertNotIn("nyc-dc1-rack-1-pdu-b", {name for pair in flow for name in pair})

    def test_both_sites(self):
        """Every network device has two supplies, and every power object of the demo data is used."""
        flow = self.flow()
        for device in Device.objects.filter(role__name__in=("Spine", "Leaf", "Border Router")):
            self.assertEqual(len([source for source, target in flow if target == device.name]), 2, device)
        names = {name for pair in flow for name in pair}
        for model in (Device, PowerFeed, PowerPanel):
            self.assertLessEqual(set(model.objects.values_list("name", flat=True)), names)

    def test_cable_layer_has_no_power_cables(self):
        """The cable layer looks the same as without the power data."""
        graph = self.get_topology(show_cables="on")
        self.assertEqual((len(graph["nodes"]), len(graph["edges"])), (16, 26))

    def test_ignored_types(self):
        """Users can hide the cables between outlets and ports, but keep the feeds."""
        IndividualOptions.objects.create(user_id=self.user.pk, ignore_cable_type="['power outlet']")
        self.assertEqual(self.flow(name="nyc-dc1-spine-1"), set())
        self.assertIn(("nyc-dc1-rpp-a-cb1", "nyc-dc1-rack-1-pdu-a"), self.flow(name="nyc-dc1-rack-1-pdu-a"))

    def test_hidden_device_ends_the_trace(self):
        """Nothing is revealed about what lies behind a hidden PDU."""
        ObjectPermission.objects.filter(object_types__model="device", users=self.user).update(
            constraints={"role__name": "Spine"}
        )
        self.assertEqual(self.flow(name="nyc-dc1-spine-1"), set())

    def test_hidden_panel_ends_the_trace(self):
        """Nothing is revealed about what feeds a hidden panel."""
        ObjectPermission.objects.filter(object_types__model="powerpanel", users=self.user).update(
            constraints={"panel_type__in": ["rpp", "transfer-switch", "utility"]}
        )
        names = {name for pair in self.flow(name="nyc-dc1-spine-1") for name in pair}
        self.assertIn("nyc-dc1-rpp-a", names)
        # The feed into the visible panel can be viewed, but not the panel it comes from.
        self.assertIn("ups-a-to-rpp-a", names)
        self.assertFalse(names & {"nyc-dc1-ups-a", "ats-a-to-ups-a", "nyc-dc1-ats-a", "nyc-dc1-utility"})

    def test_loops(self):
        """Feeds or devices that power each other do not trace forever."""
        utility = PowerPanel.objects.get(name="nyc-dc1-utility")
        PowerFeed.objects.create(
            name="Backfeed",
            power_panel=PowerPanel.objects.get(name="nyc-dc1-ups-a"),
            destination_panel=utility,
            status=Status.objects.get(name="Active"),
        )
        pdus = [self.demo_device(f"nyc-dc1-rack-1-pdu-{path}") for path in "ab"]
        for device, other in (pdus, pdus[::-1]):
            port = PowerPort.objects.create(device=device, name="Loop")
            connect(other.power_outlets.get(name="Outlet 24"), port)
        flow = self.flow(name="nyc-dc1-spine-1")
        self.assertIn(("Backfeed", utility.name), flow)
        self.assertIn((pdus[0].name, pdus[1].name), flow)
        self.assertIn((pdus[1].name, pdus[0].name), flow)

    def test_query_count(self):
        """Tracing every device takes no more queries than tracing the devices of one site."""
        counts = []
        for params in ({"location": "LAX-DC1"}, {"location": "LAX-DC1"}, {}):
            with CaptureQueriesContext(connection) as queries:
                self.get_topology(show_power="on", **params)
            counts.append(len(queries))
        self.assertLessEqual(counts[2], counts[1] + 3)

    def test_icons(self):
        """A UPS has its own icon, whether it is a device or a power panel."""
        graph = self.get_topology(show_power="on")
        images = {node["name"]: node["image"].rsplit("/", 1)[1] for node in graph["nodes"]}
        self.assertEqual(images["nyc-dc1-ups-a"], "ups.svg")
        self.assertEqual(images["lax-dc1-rack-1-ups-a"], "ups.svg")
        self.assertEqual(images["nyc-dc1-utility"], "power-panel.svg")
        self.assertEqual(images["nyc-dc1-rpp-a-cb1"], "power-feed.svg")
