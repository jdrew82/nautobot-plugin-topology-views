"""Tests for the BGP layer, which needs the BGP Models app."""

import subprocess
import sys
import tempfile
from io import StringIO
from pathlib import Path
from unittest import skipUnless

from django.conf import settings
from django.core.management import call_command
from django.db import connection
from django.test import SimpleTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from nautobot.dcim.models import Device
from nautobot.extras.models import Status
from nautobot.ipam.models import IPAddress
from nautobot.users.models import ObjectPermission

import nautobot_topology
from nautobot_topology.graph.optional import HAS_BGP_MODELS
from nautobot_topology.graph.render import EDGE_STYLES
from nautobot_topology.models import IndividualOptions, TopologyView
from nautobot_topology.tests.base import TopologyTestCase

if HAS_BGP_MODELS:
    from nautobot_bgp_models import models as bgp
else:
    bgp = None  # pylint: disable=invalid-name

EBGP, IBGP, DISABLED = EDGE_STYLES["ebgp"]["color"], EDGE_STYLES["ibgp"]["color"], "#9e9e9e"
VIEW_PERMISSIONS = (
    "ipam.view_ipaddress",
    "nautobot_bgp_models.view_autonomoussystem",
    "nautobot_bgp_models.view_bgproutinginstance",
    "nautobot_bgp_models.view_peerendpoint",
    "nautobot_bgp_models.view_peerendpointaddressfamily",
    "nautobot_bgp_models.view_peergroupaddressfamily",
    "nautobot_bgp_models.view_peering",
)


@skipUnless(HAS_BGP_MODELS, "The BGP Models app is not installed")
class BgpTopologyTest(TopologyTestCase):
    """BGP sessions of the demo sites."""

    demo_options = ("--no-power",)

    def setUp(self):
        """Also permit viewing everything that the BGP layer can show."""
        super().setUp()
        self.add_permissions(*VIEW_PERMISSIONS)

    def bgp(self, **params):
        """Return the graph of the BGP layer."""
        return self.get_topology(show_bgp="on", **params)

    def edge(self, graph, *names):
        """Return the only edge between two nodes."""
        ids = {node["id"] for node in graph["nodes"] if node["name"] in names}
        (edge,) = (edge for edge in graph["edges"] if {edge["from"], edge["to"]} == ids)
        return edge

    def limit(self, model, **constraints):
        """Only let the user view some of the objects of a type."""
        ObjectPermission.objects.filter(object_types__model=model, users=self.user).update(constraints=constraints)

    @staticmethod
    def instance(device_name):
        """Return the routing instance of a demo device."""
        return bgp.BGPRoutingInstance.objects.get(device__name=device_name)

    def peer(self, *ends):
        """Create a session between two endpoints."""
        peering = bgp.Peering.objects.create(status=Status.objects.get(name="Active"))
        for fields in ends:
            bgp.PeerEndpoint.objects.create(peering=peering, **fields)
        return peering

    def test_demo_sessions(self):
        """Every session is drawn once, in the color of its type."""
        graph = self.bgp()
        colors = [edge["color"] for edge in graph["edges"]]
        self.assertEqual(len(colors), bgp.Peering.objects.count())
        self.assertEqual(len(colors), 32)
        self.assertEqual(colors.count(IBGP), 2)
        self.assertEqual(colors.count(DISABLED), 1)
        self.assertEqual(colors.count(EBGP), 29)

    def test_layer_is_off_by_default(self):
        """Other layers do not draw BGP sessions."""
        graph = self.get_topology(show_cables="on")
        self.assertFalse([edge for edge in graph["edges"] if "BGP" in edge["title"]])

    def test_tooltip(self):
        """The tooltip tells what is configured, including what comes from the peer group."""
        leaf = self.demo_device("nyc-dc1-leaf-1").primary_ip4.host
        spine = self.demo_device("nyc-dc1-spine-1").primary_ip4.host
        edge = self.edge(self.bgp(), "nyc-dc1-leaf-1", "nyc-dc1-spine-1")
        self.assertTrue(edge["title"].startswith("eBGP Session between<br>"))
        self.assertIn(f"nyc-dc1-leaf-1 [{leaf}, AS 65101]", edge["title"])
        self.assertIn(f"nyc-dc1-spine-1 [{spine}, AS 65100]", edge["title"])
        self.assertTrue(edge["title"].endswith("<br>Status: Active<br>Address Families: IPv4 Unicast, L2 EVPN"))
        endpoint = bgp.PeerEndpoint.objects.get(
            routing_instance__device__name="nyc-dc1-leaf-1", peer__routing_instance__device__name="nyc-dc1-spine-1"
        )
        self.assertEqual(edge["href"], endpoint.peering.get_absolute_url())

    def test_disabled_session(self):
        """A session that is disabled at one end is gray and says so."""
        edge = self.edge(self.bgp(), "nyc-dc1-border-2", "lax-dc1-border-2")
        self.assertEqual(edge["color"], DISABLED)
        self.assertIn("<br>Status: Planned<br>Enabled: No", edge["title"])

    def test_external_peer(self):
        """A peer without a device is drawn as its autonomous system, once for all sessions to it."""
        graph = self.bgp()
        (node,) = (node for node in graph["nodes"] if node["name"] == "AS 64500")
        autonomous_system = bgp.AutonomousSystem.objects.get(asn=64500)
        self.assertEqual(node["id"], f"nautobot_bgp_models.autonomoussystem:{autonomous_system.pk}")
        self.assertEqual(node["href"], autonomous_system.get_absolute_url())
        self.assertIn("Transit One", node["title"])
        self.assertIn("autonomous-system", node["image"])
        peers = [pair[1] for pair in self.edge_pairs(graph) if pair[0] == "AS 64500"]
        self.assertEqual(peers, ["lax-dc1-border-1", "nyc-dc1-border-1"])
        self.assertIn("AS 64500 [198.51.100.0]", self.edge(graph, "AS 64500", "nyc-dc1-border-1")["title"])

    def test_sessions_to_other_devices(self):
        """Sessions to devices that are not selected only appear with neighbors."""
        graph = self.bgp(name="nyc-dc1-leaf-1")
        self.assertEqual(graph["edges"], [])
        graph = self.bgp(name="nyc-dc1-leaf-1", show_neighbors="on")
        self.assertEqual(self.node_names(graph), ["nyc-dc1-leaf-1", "nyc-dc1-spine-1", "nyc-dc1-spine-2"])
        self.assertEqual(len(graph["edges"]), 2)

    def test_neighbor_without_a_cable(self):
        """Neighbors include peers that are several hops away."""
        loopbacks = [self.instance(f"{site}-dc1-leaf-4") for site in ("nyc", "lax")]
        self.peer(*({"routing_instance": instance, "source_ip": instance.router_id} for instance in loopbacks))
        graph = self.bgp(name="nyc-dc1-leaf-4", show_neighbors="on")
        self.assertIn(("lax-dc1-leaf-4", "nyc-dc1-leaf-4"), self.edge_pairs(graph))

    def test_as_number_from_peer_group_template(self):
        """The AS number of an endpoint, group or template takes precedence over the routing instance's."""
        leaf, spine = self.instance("nyc-dc1-leaf-1"), self.instance("nyc-dc1-leaf-2")
        local_as = bgp.AutonomousSystem.objects.get(asn=65102)
        template = bgp.PeerGroupTemplate.objects.create(name="Local AS", autonomous_system=local_as)
        group = bgp.PeerGroup.objects.create(name="G", routing_instance=leaf, peergroup_template=template)
        self.peer({"routing_instance": leaf, "peer_group": group}, {"routing_instance": spine})
        edge = self.edge(self.bgp(), "nyc-dc1-leaf-1", "nyc-dc1-leaf-2")
        self.assertEqual(edge["color"], IBGP)
        self.assertIn("nyc-dc1-leaf-1 [AS 65102]", edge["title"])

    def test_unnumbered_session(self):
        """Without an address, the tooltip names the interface."""
        ends = [
            {
                "routing_instance": self.instance(name),
                "source_interface": self.demo_interface(name, "Ethernet1"),
            }
            for name in ("nyc-dc1-leaf-1", "nyc-dc1-leaf-2")
        ]
        self.peer(*ends)
        self.assertIn(
            "nyc-dc1-leaf-1 [Ethernet1, AS 65101]", self.edge(self.bgp(), "nyc-dc1-leaf-1", "nyc-dc1-leaf-2")["title"]
        )

    def test_incomplete_data(self):
        """Peerings with one end, or with an external peer without an AS number, are left out."""
        leaf = self.instance("nyc-dc1-leaf-1")
        self.peer({"routing_instance": leaf})
        self.peer({"routing_instance": leaf}, {})
        self.assertEqual(len(self.bgp()["edges"]), 32)

    def test_hidden_objects(self):
        """Without permission to view one of the objects that make up a session, it is not drawn."""
        lax = {"device__location__name": "LAX-DC1"}
        for model, constraints in (
            ("device", {"location__name": "NYC-DC1"}),
            ("bgproutinginstance", {"device__location__name": "NYC-DC1"}),
            ("peerendpoint", {"routing_instance__device__location__name": "NYC-DC1"}),
        ):
            with self.subTest(model=model):
                self.limit(model, **constraints)
                graph = self.bgp(show_neighbors="on")
                self.assertTrue(graph["edges"])
                self.assertNotIn("lax-dc1", str(graph))
                # In particular, a peer whose device is hidden must not look like an external one.
                hidden = bgp.BGPRoutingInstance.objects.filter(**lax).values_list("autonomous_system__asn", flat=True)
                self.assertFalse({f"AS {asn}" for asn in hidden} & set(self.node_names(graph)))
                ObjectPermission.objects.filter(object_types__model=model, users=self.user).update(constraints=None)

    def test_hidden_peerings(self):
        """Without permission to view peerings, the layer is empty."""
        self.limit("peering", pk__isnull=True)
        self.assertEqual(self.bgp()["edges"], [])

    def test_hidden_details(self):
        """The tooltip leaves out AS numbers, addresses and address families that the user may not view."""
        for model in ("autonomoussystem", "ipaddress", "peergroupaddressfamily"):
            self.limit(model, pk__isnull=True)
        graph = self.bgp(location="NYC-DC1")
        edge = self.edge(graph, "nyc-dc1-leaf-1", "nyc-dc1-spine-1")
        self.assertIn("BGP Session between<br>", edge["title"])
        self.assertNotIn("eBGP", edge["title"])
        self.assertNotIn("[", edge["title"])
        self.assertNotIn("Address Families", edge["title"])
        self.assertFalse([name for name in self.node_names(graph) if name.startswith("AS ")])

    def test_values_are_escaped(self):
        """The description of an AS cannot inject HTML."""
        bgp.AutonomousSystem.objects.filter(asn=64500).update(description="<img src=x onerror=alert(1)>")
        self.assertNotIn("<img", str(self.bgp()))

    def test_query_count_does_not_grow(self):
        """Drawing more sessions does not take more queries."""
        counts = []
        for params in ({"name": "nyc-dc1-border-1"}, {"name": "nyc-dc1-border-1"}, {}):
            with CaptureQueriesContext(connection) as queries:
                self.bgp(show_neighbors="on", **params)
            counts.append(len(queries))
        self.assertLessEqual(counts[2], counts[1] + 3)

    def test_individual_option(self):
        """The layer can be part of a user's defaults."""
        IndividualOptions.objects.update_or_create(user_id=self.user.pk, defaults={"show_bgp": True})
        response = self.client.get(reverse(self.home_url))
        self.assertIn("show_bgp=on", response.url)

    def test_saved_position(self):
        """A saved view keeps the position of an autonomous system."""
        node = f"nautobot_bgp_models.autonomoussystem:{bgp.AutonomousSystem.objects.get(asn=64500).pk}"
        view = TopologyView.objects.create(name="BGP", positions={node: [120, -40]})
        self.add_permissions("nautobot_topology.view_topologyview")
        (found,) = (item for item in self.bgp(view=view.pk)["nodes"] if item["id"] == node)
        self.assertEqual((found["x"], found["y"], found["physics"]), (120, -40, False))

    def test_drawio_export(self):
        """The export contains the sessions and their dash pattern."""
        with override_settings(STATIC_ROOT=str(Path(nautobot_topology.__file__).parent / "static")):
            response = self.client.get("/api/plugins/topology/xml-export/", {"show_bgp": "on"})
        self.assertHttpStatus(response, 200)
        self.assertIn(b"dashPattern=12 6", response.content)

    def test_flush(self):
        """Flushing the demo data also removes its BGP objects."""
        call_command("populate_topology_demo", "--flush", stdout=StringIO())
        self.assertFalse(Device.objects.exists())
        self.assertFalse(IPAddress.objects.exists())
        for model in (bgp.Peering, bgp.PeerEndpoint, bgp.BGPRoutingInstance, bgp.AutonomousSystem):
            self.assertFalse(model.objects.exists())


class WithoutBgpModelsTest(SimpleTestCase):
    """This app also works if the BGP Models app is not installed."""

    SCRIPT = """
import sys
import nautobot
nautobot.setup(config_path=sys.argv[1])
from django.core.management import call_command
call_command("check")
from nautobot_topology.forms import DeviceFilterForm, IndividualOptionsForm
from nautobot_topology.graph.providers import PROVIDERS
assert "nautobot_bgp_models" not in sys.modules
assert "show_bgp" not in DeviceFilterForm().fields
assert "show_bgp" not in IndividualOptionsForm().fields
assert "show_power" in DeviceFilterForm().fields
assert "show_bgp" not in {provider.flag for provider in PROVIDERS}
"""

    def test_start_without_bgp_models(self):
        """Nautobot starts and the options of the BGP layer are hidden."""
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "nautobot_config.py"
            source = Path(settings.SETTINGS_PATH).read_text(encoding="utf-8")
            database = connection.settings_dict["NAME"]
            overrides = f'PLUGINS = ["nautobot_topology"]\nDATABASES["default"]["NAME"] = {database!r}\n'
            config.write_text(f"{source}\n{overrides}", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-c", self.SCRIPT, str(config)], capture_output=True, check=False, text=True
            )
        self.assertEqual(result.returncode, 0, result.stderr)
