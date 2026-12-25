"""BGP sessions, as documented in the BGP Models app. Only import this module if that app is installed."""

from collections import defaultdict

from django.db.models import Q
from nautobot.dcim.models import Device, Interface
from nautobot.ipam.models import IPAddress
from nautobot_bgp_models.choices import AFISAFIChoices
from nautobot_bgp_models.models import (
    AutonomousSystem,
    BGPRoutingInstance,
    PeerEndpoint,
    PeerEndpointAddressFamily,
    PeerGroupAddressFamily,
    Peering,
)

from nautobot_topology.graph.base import Edge, Endpoint, NodeRef, Provider

DISABLED_COLOR = "9e9e9e"


def inherited(endpoint, field):
    """Return the id in a foreign key of a peer endpoint, which it can inherit as described in the BGP Models app."""
    group = endpoint.peer_group
    template = group.peergroup_template if group else None
    for source in (endpoint, group, template, endpoint.routing_instance):
        if value := getattr(source, f"{field}_id", None):
            return value
    return None


class BgpProvider(Provider):
    """BGP sessions between devices, and to autonomous systems whose routers are not in Nautobot."""

    flag = "show_bgp"

    def sessions(self):
        """Return the pairs of peer endpoints of the selected devices' peerings."""
        peerings = self.context.viewable(Peering).filter(endpoints__routing_instance__device__in=self.context.devices)
        # An endpoint without a routing instance is outside of the network. If the user may not view the routing
        # instance, leave out the endpoint instead of presenting it as an external one.
        instances = self.context.viewable(BGPRoutingInstance)
        endpoints = (
            self.context.viewable(PeerEndpoint)
            .filter(Q(routing_instance__isnull=True) | Q(routing_instance__in=instances), peering__in=peerings)
            .select_related("peering__status", "peer_group__peergroup_template", "routing_instance")
            .order_by("peering_id", "pk")
        )
        by_peering = defaultdict(list)
        for endpoint in endpoints:
            by_peering[endpoint.peering_id].append(endpoint)
        return [pair for pair in by_peering.values() if len(pair) == 2]

    def neighbors(self):
        """Return the devices that have a BGP session with the selected devices."""
        return {
            endpoint.routing_instance.device_id
            for pair in self.sessions()
            for endpoint in pair
            if endpoint.routing_instance
        }

    def collect(self, graph):
        """Add an edge for each session."""
        sessions = self.sessions()
        details = _Details(self.context, [endpoint for pair in sessions for endpoint in pair])
        for pair in sessions:
            nodes = [self.node(endpoint) for endpoint in pair]
            if any(node is None or (node.model is Device and node.pk not in self.context.devices) for node in nodes):
                continue
            enabled = all(endpoint.get_inherited_field("enabled")[0] for endpoint in pair)
            peering = pair[0].peering
            graph.add_edge(
                Edge(
                    details.kind(pair),
                    *(Endpoint(node, details.port(node, endpoint)) for node, endpoint in zip(nodes, pair)),
                    url=peering.get_absolute_url(),
                    color="" if enabled else DISABLED_COLOR,
                    details=(
                        ("Status", peering.status.name if peering.status else None),
                        ("Enabled", None if enabled else "No"),
                        ("Address Families", details.families(pair)),
                    ),
                )
            )

    @staticmethod
    def node(endpoint):
        """Return the device of an endpoint, or its autonomous system if it has no device."""
        if endpoint.routing_instance:
            return NodeRef(Device, endpoint.routing_instance.device_id)
        autonomous_system = inherited(endpoint, "autonomous_system")
        return NodeRef(AutonomousSystem, autonomous_system) if autonomous_system else None


class _Details:
    """What the user may view of the objects that peer endpoints refer to."""

    def __init__(self, context, endpoints):
        self.asns = self._load(context, AutonomousSystem, endpoints, "autonomous_system", "asn")
        self.addresses = self._load(context, IPAddress, endpoints, "source_ip", "host")
        self.interfaces = self._load(context, Interface, endpoints, "source_interface", "name")

        labels = dict(AFISAFIChoices.CHOICES)
        self.by_owner = defaultdict(set)
        groups = {endpoint.peer_group_id for endpoint in endpoints if endpoint.peer_group_id}
        for model, field, owners in (
            (PeerEndpointAddressFamily, "peer_endpoint", [endpoint.pk for endpoint in endpoints]),
            (PeerGroupAddressFamily, "peer_group", groups),
        ):
            rows = context.viewable(model).filter(**{f"{field}__in": owners})
            for owner, family in rows.values_list(f"{field}_id", "afi_safi"):
                self.by_owner[owner].add(labels.get(family, family))

    @staticmethod
    def _load(context, model, endpoints, field, attribute):
        pks = {inherited(endpoint, field) for endpoint in endpoints} - {None}
        return dict(context.viewable(model).filter(pk__in=pks).values_list("pk", attribute))

    def kind(self, pair):
        """Return whether a session is external or internal, if the user may view both AS numbers."""
        local, remote = (self.asns.get(inherited(endpoint, "autonomous_system")) for endpoint in pair)
        if local is None or remote is None:
            return "bgp"
        return "ibgp" if local == remote else "ebgp"

    def port(self, node, endpoint):
        """Return the address or interface that an endpoint uses, and its AS number."""
        source = self.addresses.get(inherited(endpoint, "source_ip"))
        if source is None:
            source = self.interfaces.get(inherited(endpoint, "source_interface"))
        asn = self.asns.get(inherited(endpoint, "autonomous_system"))
        # The name of an autonomous system's node already contains the number.
        parts = [source, f"AS {asn}" if asn is not None and node.model is Device else None]
        return ", ".join(part for part in parts if part)

    def families(self, pair):
        """Return the address families that are configured at either end."""
        owners = {owner for endpoint in pair for owner in (endpoint.pk, endpoint.peer_group_id)}
        return ", ".join(sorted(set().union(*(self.by_owner[owner] for owner in owners if owner in self.by_owner))))
