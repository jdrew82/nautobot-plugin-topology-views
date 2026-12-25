"""Data structures shared by the graph providers, service and renderer."""

from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Set, Tuple, Type

from django.db.models import Model


@dataclass(frozen=True)
class NodeRef:
    """Reference to the object that a node stands for."""

    model: Type[Model]
    pk: Any


@dataclass(frozen=True)
class Endpoint:
    """One end of an edge: a node and, if known, the port on it."""

    node: NodeRef
    port: str = ""


@dataclass(frozen=True)
class Edge:
    """A link between two nodes."""

    kind: str
    a: Endpoint
    b: Endpoint
    url: str = ""
    color: str = ""
    # More (label, value) rows for the tooltip. Empty values are left out.
    details: Tuple[Tuple[str, Any], ...] = ()


@dataclass
class Graph:
    """What the providers found, and the objects loaded for it.

    Providers fill ``refs`` and ``edges`` with references only. The service then loads the objects that
    the user may view into ``nodes`` and removes every edge that has an end without a node.
    """

    refs: Set[NodeRef] = field(default_factory=set)
    edges: List[Edge] = field(default_factory=list)
    nodes: Dict[NodeRef, Model] = field(default_factory=dict)

    def add_node(self, model, pk):
        """Show an object even if no edge leads to it."""
        self.refs.add(NodeRef(model, pk))

    def add_edge(self, edge):
        """Show a link. The nodes at both ends are added with it."""
        self.edges.append(edge)


@dataclass(frozen=True)
class Context:
    """The user's request, as seen by a provider."""

    user: Any
    devices: FrozenSet
    locations: FrozenSet
    show_unconnected: bool = False
    show_cables: bool = False
    show_single_cable_logical_conns: bool = False
    ignored_types: str = ""

    def viewable(self, model):
        """Return the objects of a model that the user may view."""
        return model.objects.restrict(self.user, "view")


class Provider:
    """Adds one layer to the graph.

    Names and other details of nodes are read by the service, which enforces the user's permissions on
    them. A provider must itself use ``context.viewable()`` for anything else that it reveals, such as
    the cable or the port names of an edge.
    """

    # The request flag that enables this layer.
    flag = ""

    def __init__(self, context):
        """Keep the request."""
        self.context = context

    def neighbors(self):
        """Return the ids of devices that are linked to the selected devices."""
        return set()

    def collect(self, graph):
        """Add this layer's nodes and edges to the graph."""
        raise NotImplementedError
