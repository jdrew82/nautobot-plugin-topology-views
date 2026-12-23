"""Turns a graph into the node and edge dictionaries that vis-network and the draw.io export read."""

from django.contrib.contenttypes.models import ContentType
from django.shortcuts import get_object_or_404
from django.utils.html import format_html, format_html_join
from nautobot.circuits.models import Circuit
from nautobot.dcim.models import Device, PowerFeed, PowerPanel

from nautobot_topology.models import (
    CircuitCoordinate,
    Coordinate,
    CoordinateGroup,
    PowerFeedCoordinate,
    PowerPanelCoordinate,
    RoleImage,
)
from nautobot_topology.utils import LinePattern, find_image_url, get_model_slug

# Prefix of the node id, which the page sends back when it saves a position.
ID_PREFIXES = {Circuit: "c", Device: "", PowerFeed: "f", PowerPanel: "p"}

COORDINATE_MODELS = {
    Circuit: CircuitCoordinate,
    Device: Coordinate,
    PowerFeed: PowerFeedCoordinate,
    PowerPanel: PowerPanelCoordinate,
}

EDGE_TITLES = {"cable": "Cable", "logical": "Interface Connection", "power": "Power Connection"}

EDGE_STYLES = {
    "circuit": {"dashes": True},
    "logical": {"dashes": LinePattern.logical, "width": 3, "color": "#f1c232"},
    "power": {"dashes": LinePattern.power},
}


def render_graph(graph, group_id="default"):
    """Return the topology as JSON-serializable data, or None if there is no graph."""
    if graph is None:
        return None
    positions = _saved_positions(graph, group_id)
    images = _Images()
    return {
        "nodes": [_node(ref, obj, positions.get(ref), images.url(obj)) for ref, obj in graph.nodes.items()],
        "edges": [_edge(number, edge, graph.nodes) for number, edge in enumerate(graph.edges, start=1)],
        "group": group_id,
    }


def _node_id(ref):
    return f"{ID_PREFIXES[ref.model]}{ref.pk}"


def _label(obj):
    if isinstance(obj, Circuit):
        return obj.cid
    if isinstance(obj, Device) and not obj.name:
        return str(obj.device_type)
    return obj.name


def _details(obj):
    """Return the (label, value) rows of a node's tooltip. Empty values are left out."""
    if isinstance(obj, Circuit):
        return [("Provider", obj.provider.name), ("Type", obj.circuit_type.name)]
    if isinstance(obj, PowerPanel):
        return [("Location", obj.location.name)]
    if isinstance(obj, PowerFeed):
        return [
            ("Power Panel", obj.power_panel.name),
            ("Type", obj.type),
            ("Supply", obj.supply),
            ("Phase", obj.phase),
            ("Amperage", obj.amperage),
            ("Voltage", obj.voltage),
        ]
    position = obj.position
    if position is not None and obj.face:
        position = f"{position} ({obj.face})"
    return [
        ("Type", obj.device_type.model),
        ("Role", obj.role.name),
        ("Serial", obj.serial),
        ("IP Address", obj.primary_ip.address if obj.primary_ip else None),
        ("Location", obj.location.name),
        ("Rack", obj.rack.name if obj.rack else None),
        ("Position", position),
    ]


def _node(ref, obj, position, image):
    label = _label(obj)
    # The page inserts titles as HTML, so every value must be escaped.
    rows = format_html_join(
        "", "<tr><th>{}: </th><td>{}</td></tr>", [row for row in _details(obj) if row[1] not in (None, "")]
    )
    # vis-network needs coordinates on every node. Otherwise it misplaces those that have a saved position.
    x, y = position or (0, 0)
    node = {
        "id": _node_id(ref),
        "name": label,
        "label": label,
        "title": format_html("<table><tbody> {}</tbody></table>", rows),
        "shape": "image",
        "image": image,
        "href": obj.get_absolute_url(),
        "physics": position is None,
        "x": x,
        "y": y,
    }
    if isinstance(obj, Device) and obj.role.color:
        node["color.border"] = f"#{obj.role.color}"
    return node


def _edge(number, edge, nodes):
    title = EDGE_TITLES.get(edge.kind, edge.kind)
    ends = []
    for end in (edge.a, edge.b):
        obj = nodes[end.node]
        port = end.port
        if isinstance(obj, Circuit):
            port = obj.provider.name
            title = format_html("Circuit provider: {}<br>Termination", port)
        ends.append(format_html("{} [{}]", _label(obj), port) if port else _label(obj))

    data = {
        "id": number,
        "from": _node_id(edge.a.node),
        "to": _node_id(edge.b.node),
        "color": "#2b7ce9",
        # The page inserts titles as HTML, so every value must be escaped.
        "title": format_html("{} between<br>{}<br>{}", title, *ends),
        **EDGE_STYLES.get(edge.kind, {}),
    }
    if edge.url:
        data["href"] = edge.url
    if edge.color:
        data["color"] = f"#{edge.color}"
    return data


def _saved_positions(graph, group_id):
    """Map nodes to their saved (x, y) position in the coordinate group."""
    if group_id in (None, "default"):
        group_id = Coordinate.get_or_create_default_group()
    else:
        group_id = get_object_or_404(CoordinateGroup, pk=group_id).pk

    positions = {ref: _custom_field_position(obj) for ref, obj in graph.nodes.items()}
    for model in {ref.model for ref in graph.nodes}:
        rows = COORDINATE_MODELS[model].objects.filter(group=group_id or None).values_list("device_id", "x", "y")
        saved = {pk: (x, y) for pk, x, y in rows}
        positions.update((ref, saved[ref.pk]) for ref in graph.nodes if ref.model is model and ref.pk in saved)
    return positions


def _custom_field_position(obj):
    """Return the position from the deprecated "coordinates" custom field, if it has one."""
    value = obj.custom_field_data.get("coordinates")
    if not value or ";" not in value:
        return None
    x, y = value.split(";")[:2]
    return int(x), int(y)


class _Images:  # pylint: disable=too-few-public-methods
    """Finds node icons, with one lookup per role or object type."""

    def __init__(self):
        self.configured = {image.object_id or image.content_type_id: image for image in RoleImage.objects.all()}
        self.urls = {}

    def url(self, obj):
        """Return the icon URL for a node's object."""
        if isinstance(obj, Device):
            key, name = obj.role_id, obj.role.name
        else:
            key, name = ContentType.objects.get_for_model(obj).pk, get_model_slug(type(obj))
        if key not in self.urls:
            image = self.configured.get(key)
            self.urls[key] = image.get_image_url() if image else find_image_url(name)
        return self.urls[key]
