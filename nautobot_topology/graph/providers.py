"""The layers of the topology."""

from django.contrib.contenttypes.models import ContentType
from django.db.models import Q
from nautobot.circuits.models import Circuit, CircuitTermination
from nautobot.dcim.models import Cable, CablePath, Device, Interface, PowerFeed, PowerPanel

from nautobot_topology.graph import cabling
from nautobot_topology.graph.base import Edge, Endpoint, NodeRef, Provider
from nautobot_topology.graph.optional import HAS_BGP_MODELS
from nautobot_topology.models import IndividualOptions

if HAS_BGP_MODELS:
    from nautobot_topology.graph.bgp import BgpProvider

DATA_TYPES = frozenset(value for value, _ in IndividualOptions.CHOICES) - {"power outlet", "power port"}
POWER_TYPES = frozenset(("power feed", "power outlet", "power port"))
NEIGHBOR_TYPES = frozenset(("interface", "front port", "rear port"))


def cable_types(connection):
    """Return the types of the two connected ports."""
    return {cabling.termination_type(connection.a), cabling.termination_type(connection.b)}


class CableProvider(Provider):
    """Data and console cables between devices."""

    flag = "show_cables"

    def connections(self):
        """Yield each cable connection of the selected devices with its endpoints."""
        cables = cabling.cables_on_devices(self.context.viewable(Cable), self.context.devices)
        for connection in cabling.connections(cables):
            ends = cabling.endpoint(connection.a), cabling.endpoint(connection.b)
            # A breakout cable can also connect devices that are not selected.
            if all(ends) and any(end.node.pk in self.context.devices for end in ends):
                yield connection, ends

    def neighbors(self):
        """Return the devices that are cabled to the selected devices."""
        return {
            end.node.pk
            for connection, ends in self.connections()
            if cable_types(connection) <= NEIGHBOR_TYPES
            for end in ends
        }

    def collect(self, graph):
        """Add an edge for each cable connection."""
        for connection, ends in self.connections():
            types = cable_types(connection)
            if not types <= DATA_TYPES or any(name in self.context.ignored_types for name in types):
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
    """Power cables, feeds and panels, from the selected devices back to the source."""

    flag = "show_power"

    def collect(self, graph):
        """Add what powers the devices and what they power."""
        feeds = self.trace_devices(graph)
        if self.context.show_unconnected:
            panels = self.context.viewable(PowerPanel).filter(location__in=self.context.locations)
            for pk in panels.values_list("pk", flat=True):
                graph.add_node(PowerPanel, pk)
            local_feeds = self.context.viewable(PowerFeed).filter(power_panel__in=panels)
            feeds.update(local_feeds.values_list("pk", flat=True))
        self.trace_panels(graph, feeds)

    def trace_devices(self, graph):
        """Follow power cables from device to device and return the power feeds at their end."""
        feeds, drawn = set(), set()
        done, current = set(), set(self.context.devices)
        while current:
            suppliers = set()
            cables = cabling.cables_on_devices(self.context.viewable(Cable), current)
            for connection in cabling.connections(cables):
                types = cable_types(connection)
                if not types <= POWER_TYPES or any(name in self.context.ignored_types for name in types):
                    continue
                consumer, supplier = connection.a, connection.b
                if cabling.termination_type(consumer) != "power port":
                    consumer, supplier = supplier, consumer
                source, target = cabling.endpoint(supplier), cabling.endpoint(consumer)
                if source is None or target is None:
                    continue
                # Beyond the selected devices, only follow the power upstream.
                if target.node.pk not in current and source.node.pk not in self.context.devices:
                    continue
                if source.node.model is PowerFeed:
                    feeds.add(source.node.pk)
                elif target.node.pk in current:
                    suppliers.add(source.node.pk)
                if connection.cable.pk not in drawn:
                    drawn.add(connection.cable.pk)
                    cable = connection.cable
                    graph.add_edge(Edge("power cable", source, target, url=cable.get_absolute_url(), color=cable.color))
            done |= current
            # Do not reveal what is behind a device that the user may not view.
            current = set(self.context.viewable(Device).filter(pk__in=suppliers - done).values_list("pk", flat=True))
        return feeds

    def trace_panels(self, graph, feeds):
        """Follow power feeds from panel to panel, up to panels that no other panel feeds."""
        done = set()
        while feeds:
            done |= feeds
            sources = set()
            rows = self.context.viewable(PowerFeed).filter(pk__in=feeds)
            for pk, panel, destination in rows.values_list("pk", "power_panel", "destination_panel"):
                sources.add(panel)
                feed = Endpoint(NodeRef(PowerFeed, pk))
                graph.add_edge(Edge("power", Endpoint(NodeRef(PowerPanel, panel)), feed))
                if destination:
                    graph.add_edge(Edge("power", feed, Endpoint(NodeRef(PowerPanel, destination))))
            viewable = self.context.viewable(PowerPanel).filter(pk__in=sources)
            upstream = self.context.viewable(PowerFeed).filter(destination_panel__in=viewable)
            feeds = set(upstream.values_list("pk", flat=True)) - done


PROVIDERS = [CircuitProvider, PowerProvider, LogicalConnectionProvider, CableProvider]
if HAS_BGP_MODELS:
    PROVIDERS.append(BgpProvider)
