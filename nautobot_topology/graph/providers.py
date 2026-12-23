"""The layers of the topology."""

from django.contrib.contenttypes.models import ContentType
from django.db.models import Q
from nautobot.circuits.models import Circuit, CircuitTermination
from nautobot.dcim.models import Cable, CablePath, Device, Interface, PowerFeed, PowerPanel

from nautobot_topology.graph import cabling
from nautobot_topology.graph.base import Edge, Endpoint, NodeRef, Provider
from nautobot_topology.models import IndividualOptions

SUPPORTED_TYPES = frozenset(value for value, _ in IndividualOptions.CHOICES)
NEIGHBOR_TYPES = frozenset(("interface", "front port", "rear port"))


class CableProvider(Provider):
    """Cables between devices."""

    flag = "show_cables"

    def connections(self):
        """Yield each cable connection of the selected devices with its endpoints."""
        cables = cabling.cables_on_devices(self.context.viewable(Cable), self.context.devices)
        for connection in cabling.connections(cables):
            ends = cabling.endpoint(connection.a), cabling.endpoint(connection.b)
            # A breakout cable can also connect devices that are not selected.
            if all(ends) and any(end.node.pk in self.context.devices for end in ends):
                yield connection, ends

    @staticmethod
    def types(connection):
        """Return the types of the two connected ports."""
        return {cabling.termination_type(connection.a), cabling.termination_type(connection.b)}

    def neighbors(self):
        """Return the devices that are cabled to the selected devices."""
        return {
            end.node.pk
            for connection, ends in self.connections()
            if self.types(connection) <= NEIGHBOR_TYPES
            for end in ends
        }

    def collect(self, graph):
        """Add an edge for each cable connection."""
        for connection, ends in self.connections():
            types = self.types(connection)
            if not types <= SUPPORTED_TYPES or any(name in self.context.ignored_types for name in types):
                continue
            cable = connection.cable
            graph.add_edge(Edge("cable", *ends, url=cable.get_absolute_url(), color=cable.color))


class LogicalConnectionProvider(Provider):
    """Interfaces that are connected end to end, possibly through patch panels."""

    flag = "show_logical_connections"

    def interfaces(self):
        """Map the viewable interfaces of the selected devices to their endpoints."""
        modules = cabling.modules_in(self.context.devices)
        rows = (
            self.context.viewable(Interface)
            .filter(Q(device__in=self.context.devices) | Q(module__in=modules))
            .values_list("pk", "name", "device_id", "module_id")
        )
        return {pk: Endpoint(NodeRef(Device, device or modules[module]), name) for pk, name, device, module in rows}

    @staticmethod
    def paths(interfaces):
        """Return the active paths that start at the interfaces and end at an interface."""
        interface_type = ContentType.objects.get_for_model(Interface)
        return CablePath.objects.filter(
            is_active=True,
            origin_type=interface_type,
            origin_id__in=interfaces,
            destination_type=interface_type,
        ).order_by("origin_id", "destination_id")

    def neighbors(self):
        """Return the devices that are logically connected to the selected devices."""
        destinations = self.paths(self.interfaces()).values_list("destination_id", flat=True)
        found = self.context.viewable(Interface).filter(pk__in=list(destinations))
        return {end.node.pk for end in map(cabling.endpoint, found) if end}

    def collect(self, graph):
        """Add an edge for each pair of connected interfaces."""
        interfaces = self.interfaces()
        hide_single = self.context.show_cables and not self.context.show_single_cable_logical_conns
        seen = set()
        for path in self.paths(interfaces):
            pair = frozenset((path.origin_id, path.destination_id))
            if path.destination_id not in interfaces or pair in seen:
                continue
            # With a single cable, the cable layer already shows the same link.
            if hide_single and len(path.path) == 1:
                continue
            seen.add(pair)
            url = f"{Interface(pk=path.origin_id).get_absolute_url()}trace/"
            graph.add_edge(Edge("logical", interfaces[path.origin_id], interfaces[path.destination_id], url=url))


class CircuitProvider(Provider):
    """Circuits and the cables that connect them."""

    flag = "show_circuit"

    def collect(self, graph):
        """Add circuits at the selected devices' locations or on provider networks."""
        terminations = dict(
            CircuitTermination.objects.filter(
                Q(location__in=self.context.locations) | Q(provider_network__isnull=False),
                circuit__in=self.context.viewable(Circuit),
            ).values_list("pk", "circuit_id")
        )
        if self.context.show_unconnected:
            for circuit_id in terminations.values():
                graph.add_node(Circuit, circuit_id)

        cables = cabling.cables_on_circuits(self.context.viewable(Cable), list(terminations))
        for connection in cabling.connections(cables):
            ends = cabling.endpoint(connection.a), cabling.endpoint(connection.b)
            if not all(ends):
                continue
            devices = [end.node.pk for end in ends if end.node.model is Device]
            if self.context.devices.issuperset(devices) and (devices or self.context.show_unconnected):
                cable = connection.cable
                graph.add_edge(Edge("circuit", *ends, url=cable.get_absolute_url(), color=cable.color))


class PowerProvider(Provider):
    """Power feeds and the panels that supply them."""

    flag = "show_power"

    def collect(self, graph):
        """Add the feeds at the selected devices' locations that supply one of the devices."""
        panels = self.context.viewable(PowerPanel).filter(location__in=self.context.locations)
        for feed in self.context.viewable(PowerFeed).filter(power_panel__in=panels):
            if not self.context.show_unconnected:
                peer = feed.get_cable_peer()
                end = cabling.endpoint(peer) if peer else None
                if end is None or end.node.pk not in self.context.devices:
                    continue
            graph.add_edge(
                Edge(
                    "power",
                    Endpoint(NodeRef(PowerPanel, feed.power_panel_id)),
                    Endpoint(NodeRef(PowerFeed, feed.pk)),
                )
            )


PROVIDERS = [CircuitProvider, PowerProvider, LogicalConnectionProvider, CableProvider]
