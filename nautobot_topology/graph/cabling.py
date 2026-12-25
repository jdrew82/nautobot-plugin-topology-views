"""Cable access that works on every supported Nautobot version.

Nautobot 3.2 moved the ends of a cable from fields on ``Cable`` to the ``CableToCableTermination`` model
and added breakout cables, which connect more than two ports. This is the only module that depends on
the difference.
"""

# CableToCableTermination does not exist before Nautobot 3.2.
# pylint: disable=no-member

# The fields that Nautobot 3.2 removed are only used on older versions. Older linters do not know the check.
# pylint: disable=unknown-option-value
# pylint: disable=nb-removed-termination-a-b-field

from typing import NamedTuple

from django.db.models import Prefetch, Q
from nautobot.circuits.models import Circuit, CircuitTermination
from nautobot.dcim import models as dcim
from nautobot.dcim.constants import MODULE_RECURSION_DEPTH_LIMIT

from nautobot_topology.graph.base import Endpoint, NodeRef

HAS_TERMINATION_MODEL = hasattr(dcim, "CableToCableTermination")

# Fields of CableToCableTermination that refer to a component of a device.
COMPONENT_FIELDS = (
    "console_port",
    "console_server_port",
    "front_port",
    "interface",
    "power_outlet",
    "power_port",
    "rear_port",
)


class Connection(NamedTuple):
    """Two ports that a cable connects."""

    cable: dcim.Cable
    a: object
    b: object


def modules_in(device_ids):
    """Map each module installed in the devices, at any depth, to its device.

    Empty since Nautobot 3.2, which stores the device on the module's components as well.
    """
    modules = {}
    if HAS_TERMINATION_MODEL:
        return modules
    path = "parent_module_bay__parent_device"
    for _ in range(MODULE_RECURSION_DEPTH_LIMIT):
        found = dict(dcim.Module.objects.filter(**{f"{path}__in": device_ids}).values_list("pk", path))
        if not found:
            break
        modules.update(found)
        path = f"parent_module_bay__parent_module__{path}"
    return modules


def cables_on_devices(cables, device_ids):
    """Limit cables to those with an end on one of the devices or on a module in them."""
    if not HAS_TERMINATION_MODEL:
        return cables.filter(Q(_termination_a_device__in=device_ids) | Q(_termination_b_device__in=device_ids))
    cable_ids = set()
    # One query per component type, because joining them all in one query scales badly.
    for name in COMPONENT_FIELDS:
        terminations = dcim.CableToCableTermination.objects.filter(**{f"{name}__device__in": device_ids})
        cable_ids.update(terminations.order_by().values_list("cable_id", flat=True))
    return cables.filter(pk__in=cable_ids)


def cables_on_circuits(cables, termination_ids):
    """Limit cables to those with an end on one of the circuit terminations."""
    if not HAS_TERMINATION_MODEL:
        return cables.filter(Q(termination_a_id__in=termination_ids) | Q(termination_b_id__in=termination_ids))
    return cables.filter(terminations__circuit_termination__in=termination_ids).distinct()


def connections(cables):
    """Yield the pairs of ports that the cables connect. A breakout cable has several."""
    if not HAS_TERMINATION_MODEL:
        for cable in cables.prefetch_related("termination_a", "termination_b"):
            if cable.termination_a is not None and cable.termination_b is not None:
                yield Connection(cable, cable.termination_a, cable.termination_b)
        return

    terminations = dcim.CableToCableTermination.objects.select_related(
        *COMPONENT_FIELDS, "circuit_termination", "power_feed"
    )
    for cable in cables.select_related("cable_type").prefetch_related(Prefetch("terminations", terminations)):
        pairs = {}
        # Several lanes can run between the same two ports.
        for lane in cable.get_lanes():
            if lane.a_termination is not None and lane.b_termination is not None:
                pairs[lane.a_termination.pk, lane.b_termination.pk] = (lane.a_termination, lane.b_termination)
        for term_a, term_b in pairs.values():
            yield Connection(cable, term_a, term_b)


def endpoint(termination):
    """Return the graph endpoint for a cable termination, or None if it does not belong to a node."""
    if isinstance(termination, CircuitTermination):
        return Endpoint(NodeRef(Circuit, termination.circuit_id))
    if isinstance(termination, dcim.PowerFeed):
        return Endpoint(NodeRef(dcim.PowerFeed, termination.pk))
    device_id = termination.device_id
    if device_id is None:
        # The component belongs to a module, which may not be installed in a device.
        device_id = getattr(termination.parent, "pk", None)
    return Endpoint(NodeRef(dcim.Device, device_id), termination.name) if device_id else None


def termination_type(termination):
    """Return the type name that the user's options refer to, such as "front port"."""
    return str(termination._meta.verbose_name)
