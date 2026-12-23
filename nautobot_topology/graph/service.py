"""Builds a topology graph from the enabled providers."""

from collections import defaultdict
from dataclasses import replace
from uuid import UUID

from nautobot.circuits.models import Circuit
from nautobot.dcim.models import Device, PowerFeed, PowerPanel

from nautobot_topology.graph.base import Context, Graph, NodeRef
from nautobot_topology.graph.optional import HAS_BGP_MODELS, AutonomousSystem
from nautobot_topology.graph.providers import PROVIDERS, CableProvider

# The types of nodes, with the relations that the renderer reads.
NODE_TYPES = {
    Circuit: ("provider", "circuit_type"),
    Device: ("device_type__manufacturer", "location", "primary_ip4", "primary_ip6", "rack", "role"),
    PowerFeed: ("power_panel",),
    PowerPanel: ("location",),
}
if HAS_BGP_MODELS:
    NODE_TYPES[AutonomousSystem] = ("provider",)


def node_id(ref):
    """Return the id that stands for a node outside of the graph, such as on the page and in saved views."""
    return f"{ref.model._meta.label_lower}:{ref.pk}"


def parse_node_id(value):
    """Return the reference for a node id, or None if it is not valid."""
    try:
        label, pk = value.split(":")
        return NodeRef({model._meta.label_lower: model for model in NODE_TYPES}[label], UUID(pk))
    except (AttributeError, KeyError, ValueError):
        return None


def build_graph(queryset, user, flags, ignored_types="", always_shown=()):
    """Return the graph for the selected devices, or None if there are none.

    ``flags`` holds the ``show_*`` options of the request. Objects that the user may not view are left
    out, whatever the providers return. The devices in ``always_shown`` appear even if nothing links to them.
    """
    selected = dict(queryset.order_by().values_list("pk", "location_id"))
    if not selected:
        return None

    context = Context(
        user=user,
        devices=frozenset(selected),
        locations=frozenset(selected.values()),
        show_unconnected=flags["show_unconnected"],
        show_cables=flags["show_cables"],
        show_single_cable_logical_conns=flags["show_single_cable_logical_conns"],
        ignored_types=ignored_types,
    )
    enabled = [provider for provider in PROVIDERS if flags.get(provider.flag)]

    if flags["show_neighbors"]:
        # Cabled neighbors are shown even if the cable layer is off.
        neighbors = {pk for provider in {CableProvider, *enabled} for pk in provider(context).neighbors()}
        viewable = context.viewable(Device).filter(pk__in=neighbors).values_list("pk", flat=True)
        context = replace(context, devices=context.devices.union(viewable))

    graph = Graph()
    for provider in enabled:
        provider(context).collect(graph)
    if context.show_unconnected:
        for pk in selected:
            graph.add_node(Device, pk)
    for pk in always_shown:
        graph.add_node(Device, pk)

    _load_nodes(graph, context)
    return graph


def _load_nodes(graph, context):
    """Load the nodes that the user may view and drop edges that lead to any other."""
    pks = defaultdict(set)
    for ref in graph.refs.union(*({edge.a.node, edge.b.node} for edge in graph.edges)):
        pks[ref.model].add(ref.pk)

    viewable = {}
    for model, model_pks in pks.items():
        queryset = context.viewable(model).filter(pk__in=model_pks).select_related(*NODE_TYPES[model])
        viewable.update((NodeRef(model, obj.pk), obj) for obj in queryset)

    graph.edges = [edge for edge in graph.edges if edge.a.node in viewable and edge.b.node in viewable]
    # A device whose only links were dropped is not shown, unless it was added by itself.
    shown = graph.refs.union(*({edge.a.node, edge.b.node} for edge in graph.edges))
    graph.nodes = {ref: obj for ref, obj in viewable.items() if ref in shown}
