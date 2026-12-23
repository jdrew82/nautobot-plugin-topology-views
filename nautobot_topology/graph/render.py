"""Turns a graph into the node and edge dictionaries that vis-network and the draw.io export read."""

from django.contrib.contenttypes.models import ContentType
from django.utils.html import format_html, format_html_join
from nautobot.circuits.models import Circuit
from nautobot.dcim.models import Device, PowerFeed, PowerPanel

from nautobot_topology.graph.optional import HAS_BGP_MODELS, AutonomousSystem
from nautobot_topology.graph.service import node_id
from nautobot_topology.models import RoleImage
from nautobot_topology.utils import CONF_IMAGE_DIR, LinePattern, find_image_in_dir, find_image_url, get_model_slug

EDGE_TITLES = {
    "bgp": "BGP Session",
    "cable": "Cable",
    "ebgp": "eBGP Session",
    "ibgp": "iBGP Session",
    "logical": "Interface Connection",
    "power": "Power Feed",
    "power cable": "Power Cable",
}

EDGE_STYLES = {
    "bgp": {"dashes": LinePattern.bgp, "width": 2, "color": "#8e24aa"},
    "circuit": {"dashes": True},
    "ebgp": {"dashes": LinePattern.bgp, "width": 2, "color": "#8e24aa"},
    "ibgp": {"dashes": LinePattern.bgp, "width": 2, "color": "#00897b"},
    "logical": {"dashes": LinePattern.logical, "width": 3, "color": "#f1c232"},
    "power": {"dashes": LinePattern.power, "arrows": "to"},
    "power cable": {"arrows": "to"},
}


def render_graph(graph, view=None):
    """Return the topology as JSON-serializable data, or None if there is no graph.

    Nodes are placed as in the saved view, if one is given.
    """
    if graph is None:
        return None
    positions = view.positions if view else {}
    images = _Images()
    return {
        "nodes": [
            _node(ref, obj, positions.get(node_id(ref)) or _custom_field_position(obj), images.url(obj))
            for ref, obj in graph.nodes.items()
        ],
        "edges": [_edge(number, edge, graph.nodes) for number, edge in enumerate(graph.edges, start=1)],
        "view": str(view.pk) if view else None,
    }


def _label(obj):
    if isinstance(obj, Circuit):
        return obj.cid
    if HAS_BGP_MODELS and isinstance(obj, AutonomousSystem):
        return str(obj)
    if isinstance(obj, Device) and not obj.name:
        return str(obj.device_type)
    return obj.name


def _details(obj):
    """Return the (label, value) rows of a node's tooltip. Empty values are left out."""
    if isinstance(obj, Circuit):
        return [("Provider", obj.provider.name), ("Type", obj.circuit_type.name)]
    if HAS_BGP_MODELS and isinstance(obj, AutonomousSystem):
        return [("Provider", obj.provider.name if obj.provider else None), ("Description", obj.description)]
    if isinstance(obj, PowerPanel):
        return [
            ("Location", obj.location.name),
            ("Type", obj.get_panel_type_display()),
            ("Power Path", obj.get_power_path_display()),
        ]
    if isinstance(obj, PowerFeed):
        return [
            ("Power Panel", obj.power_panel.name),
            ("Type", obj.type),
            ("Supply", obj.supply),
            ("Phase", obj.phase),
            ("Amperage", obj.amperage),
            ("Voltage", obj.voltage),
            ("Breaker", ", ".join(map(str, sorted(obj.get_occupied_positions() or ())))),
            ("Power Path", obj.get_power_path_display()),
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
        "id": node_id(ref),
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

    details = format_html_join("", "<br>{}: {}", [row for row in edge.details if row[1] not in (None, "")])
    data = {
        "id": number,
        "from": node_id(edge.a.node),
        "to": node_id(edge.b.node),
        "color": "#2b7ce9",
        # The page inserts titles as HTML, so every value must be escaped.
        "title": format_html("{} between<br>{}<br>{}{}", title, *ends, details),
        **EDGE_STYLES.get(edge.kind, {}),
    }
    if edge.url:
        data["href"] = edge.url
    if edge.color:
        data["color"] = f"#{edge.color}"
    return data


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
        # Some types of power panel, such as a UPS, have an icon of their own.
        variant = obj.panel_type if isinstance(obj, PowerPanel) else ""
        if (key, variant) not in self.urls:
            image = self.configured.get(key)
            if image is None and variant and find_image_in_dir(variant, CONF_IMAGE_DIR):
                name = variant
            self.urls[key, variant] = image.get_image_url() if image else find_image_url(name)
        return self.urls[key, variant]
