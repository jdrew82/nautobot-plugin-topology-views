"""Demo data for the power topology, from the utility to the devices.

Each site has two redundant paths, A and B. Both start at the same utility and generator, which feed one
transfer switch per path. The sites show the two ways to model a UPS:

* NYC-DC1 has facility UPSs, which are power panels:
  utility > transfer switch > UPS > remote power panel > branch circuit > rack PDU > device
* LAX-DC1 has rack-mounted UPSs, which are devices:
  utility > transfer switch > panelboard > branch circuit > UPS > rack PDU > device
"""

from django.contrib.contenttypes.models import ContentType
from nautobot.dcim.models import (
    Cable,
    Device,
    DeviceType,
    Location,
    Manufacturer,
    PowerFeed,
    PowerOutlet,
    PowerPanel,
    PowerPort,
    Rack,
)
from nautobot.extras.models import Status

PATH_COLORS = {"a": "c62828", "b": "1565c0"}

# Power panels: name, type, number of breaker positions
SHARED_PANELS = [("utility", "utility", None), ("generator", "generator", None)]
PATH_PANELS = {
    "NYC-DC1": [("ats", "transfer-switch", None), ("ups", "ups", None), ("rpp", "rpp", 42)],
    "LAX-DC1": [("ats", "transfer-switch", None), ("panel", "panelboard", 42)],
}

# Feeds between panels: source, destination, voltage, amperage. "{p}" is the power path.
PANEL_FEEDS = {
    "NYC-DC1": [
        ("utility", "ats-{p}", 480, 400),
        ("generator", "ats-{p}", 480, 400),
        ("ats-{p}", "ups-{p}", 480, 200),
        ("ups-{p}", "rpp-{p}", 208, 225),
    ],
    "LAX-DC1": [
        ("utility", "ats-{p}", 208, 400),
        ("generator", "ats-{p}", 208, 400),
        ("ats-{p}", "panel-{p}", 208, 225),
    ],
}

# Device types: height, number of outlets
POWER_DEVICE_TYPES = {"UPS": ("Rack UPS 5000VA", 2, 4), "PDU": ("Rack PDU 24-outlet", 0, 24)}
UPS_POSITIONS = {"a": 39, "b": 41}

# Power supplies: device role, watts allocated to each
POWER_SUPPLIES = {"Spine": 1200, "Leaf": 350, "Border Router": 750}


class DemoPower:
    """Creates the demo power topology on top of the demo sites, racks and network devices."""

    def __init__(self, tag, get_role):
        """Keep the demo tag and the function that creates device roles."""
        self.tag = tag
        self.get_role = get_role
        self.active = Status.objects.get(name="Active")
        self.connected = Status.objects.get(name="Connected")
        self.device_types = {}
        self.roles = {}

    def create(self, sites):
        """Create the power topology for the named sites."""
        manufacturer, _ = Manufacturer.objects.get_or_create(name="Demo Power Systems")
        for role, (model, height, _) in POWER_DEVICE_TYPES.items():
            self.device_types[role], _ = DeviceType.objects.get_or_create(
                manufacturer=manufacturer, model=model, defaults={"u_height": height}
            )
            self.roles[role] = self.get_role(role, Device, color="795548", description=f"Rack {role}")

        for name in sites:
            location = Location.objects.get(name=name, tags=self.tag)
            location.location_type.content_types.add(ContentType.objects.get_for_model(PowerPanel))
            panels = self.create_panels(location)
            for number, rack in enumerate(Rack.objects.filter(location=location, tags=self.tag).order_by("name")):
                for path in PATH_COLORS:
                    source = panels[f"{PATH_PANELS[name][-1][0]}-{path}"]
                    self.create_rack_power(rack, number, path, source, has_ups=name == "LAX-DC1")

    def create_panels(self, location):
        """Create the panels of a site and the feeds between them."""
        site = location.name.lower()
        definitions = [(name, kind, breakers, "") for name, kind, breakers in SHARED_PANELS]
        for path in PATH_COLORS:
            definitions += [(f"{name}-{path}", kind, count, path) for name, kind, count in PATH_PANELS[location.name]]

        panels = {}
        for name, kind, breakers, path in definitions:
            panels[name] = self.get_or_create(
                PowerPanel,
                {"name": f"{site}-{name}", "location": location},
                {"panel_type": kind, "breaker_position_count": breakers, "power_path": path},
            )
        for path in PATH_COLORS:
            for source, destination, voltage, amperage in PANEL_FEEDS[location.name]:
                source, destination = source.format(p=path), destination.format(p=path)
                self.get_or_create(
                    PowerFeed,
                    {"name": f"{source}-to-{destination}", "power_panel": panels[source]},
                    {
                        "destination_panel": panels[destination],
                        "status": self.active,
                        "type": "redundant" if source == "generator" else "primary",
                        "power_path": path,
                        "phase": "three-phase",
                        "voltage": voltage,
                        "amperage": amperage,
                    },
                )
        return panels

    def create_rack_power(self, rack, number, path, panel, has_ups):  # pylint: disable=too-many-arguments,too-many-locals
        """Create the branch circuit, optional UPS and PDU for one path of a rack, and connect the devices."""
        position = 1 + 4 * number
        circuit = self.get_or_create(
            PowerFeed,
            {"name": f"{panel.name}-cb{position}", "power_panel": panel},
            {
                "rack": rack,
                "status": self.active,
                "power_path": path,
                "voltage": 208,
                "amperage": 30,
                "breaker_position": position,
                "breaker_pole_count": 2,
            },
        )
        source = circuit
        if has_ups:
            ups_input, ups_outlets = self.create_power_device("UPS", rack, path)
            self.connect(source, ups_input, path)
            source = ups_outlets[0]
        pdu_input, outlets = self.create_power_device("PDU", rack, path)
        self.connect(source, pdu_input, path)

        devices = Device.objects.filter(rack=rack, tags=self.tag, role__name__in=POWER_SUPPLIES).order_by("name")
        for device, outlet in zip(devices, outlets):
            supply, _ = PowerPort.objects.get_or_create(
                device=device,
                name=f"PSU{'ab'.index(path) + 1}",
                defaults={"allocated_draw": POWER_SUPPLIES[device.role.name]},
            )
            self.connect(outlet, supply, path)

    def create_power_device(self, role, rack, path):
        """Create a UPS or PDU and return its power port and its outlets."""
        attributes = {
            "device_type": self.device_types[role],
            "role": self.roles[role],
            "location": rack.location,
            "rack": rack,
            "status": self.active,
        }
        if role == "UPS":
            attributes.update(position=UPS_POSITIONS[path], face="front")
        device = self.get_or_create(Device, {"name": f"{rack.name.lower()}-{role.lower()}-{path}"}, attributes)
        port, _ = PowerPort.objects.get_or_create(device=device, name="Input")
        outlets = [
            PowerOutlet.objects.get_or_create(device=device, name=f"Outlet {number}", defaults={"power_port": port})[0]
            for number in range(1, POWER_DEVICE_TYPES[role][2] + 1)
        ]
        return port, outlets

    def get_or_create(self, model, lookup, attributes):
        """Return the object that matches the lookup, or validate and create it with the demo tag."""
        obj = model.objects.filter(**lookup).first()
        if obj is None:
            obj = model(**lookup, **attributes)
            obj.validated_save()
        obj.tags.add(self.tag)
        return obj

    def connect(self, source, target, path):
        """Connect a feed or outlet to a power port, unless the port is already connected."""
        if target.cable is not None:
            return
        cable = Cable(
            termination_a_type=ContentType.objects.get_for_model(source),
            termination_a_id=source.pk,
            termination_b_type=ContentType.objects.get_for_model(target),
            termination_b_id=target.pk,
            type="power",
            color=PATH_COLORS[path],
            status=self.connected,
        )
        cable.validated_save()
        cable.tags.add(self.tag)
