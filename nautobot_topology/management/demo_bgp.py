"""Demo data for the BGP layer, on top of the demo sites and network devices.

Each site is an eBGP fabric: the spines share an AS, every leaf has its own, and the border routers share
another one, with an iBGP session between them. Border routers also have eBGP sessions over the WAN and to
two internet providers, whose routers are not in Nautobot.

Only import this module if the BGP Models app is installed.
"""

from nautobot.circuits.models import Provider
from nautobot.dcim.models import Device, Interface
from nautobot.ipam.models import IPAddress, IPAddressToInterface, Namespace, Prefix
from nautobot_bgp_models.choices import AFISAFIChoices
from nautobot_bgp_models.models import (
    AutonomousSystem,
    BGPRoutingInstance,
    PeerEndpoint,
    PeerEndpointAddressFamily,
    PeerGroup,
    PeerGroupAddressFamily,
    Peering,
)

SITE_ASNS = {"NYC-DC1": 65100, "LAX-DC1": 65200}
BORDER_OFFSET = 50

# Internet providers: name, AS number and peering network, from the ranges for documentation
TRANSIT = [("Transit One", 64500, "198.51.100.0/24"), ("Transit Two", 64501, "203.0.113.0/24")]
TRANSIT_INTERFACE = "TenGigE0/0/0/8"


class DemoBgp:
    """Creates the demo BGP sessions."""

    def __init__(self, tag, get_status):
        """Keep the demo tag and the function that finds a status for a model."""
        self.tag = tag
        self.get_status = get_status
        self.count = 0

    @staticmethod
    def flush(tag):
        """Delete the demo BGP objects and return what was deleted."""
        deleted = []
        for objects in (
            Peering.objects.filter(pk__in=PeerEndpoint.objects.filter(tags=tag).values("peering")),
            BGPRoutingInstance.objects.filter(tags=tag),
            AutonomousSystem.objects.filter(tags=tag),
            Provider.objects.filter(tags=tag, name__in=[name for name, *_ in TRANSIT]),
        ):
            deleted.append((objects.model._meta.verbose_name_plural, objects.count()))
            objects.delete()
        return deleted

    def create(self, sites):  # pylint: disable=too-many-locals
        """Create the BGP sessions of each site and between them. Return their number."""
        borders = {number: [] for number in range(1, len(TRANSIT) + 1)}
        for site_index, site in enumerate(sites):
            name, asn = site.lower(), SITE_ASNS[site]
            spines = [self._instance(f"{name}-spine-{number}", asn) for number in (1, 2)]
            leaves = [self._instance(f"{name}-leaf-{number}", asn + number) for number in range(1, 5)]
            site_borders = [self._instance(f"{name}-border-{number}", asn + BORDER_OFFSET) for number in borders]

            for spine in spines:
                for peer in leaves:
                    self._peer(self._fabric_end(spine), self._fabric_end(peer))
                for peer in site_borders:
                    self._peer(self._fabric_end(spine), self._fabric_end(peer))
            self._peer(*({"routing_instance": border, "source_ip": border.router_id} for border in site_borders))

            for number, border in enumerate(site_borders, start=1):
                borders[number].append(border)
                self._transit(border, *TRANSIT[number - 1], offset=2 * site_index)

        for number, ends in borders.items():
            # The session on the second link is documented, but not in use yet.
            planned = number > 1
            self._peer(
                *(
                    {"routing_instance": end, "source_ip": self._wan_address(end), "enabled": not planned}
                    for end in ends
                ),
                status="Planned" if planned else "Active",
            )
        return self.count

    def _autonomous_system(self, asn, **fields):
        fields["status"] = self.get_status("Active", AutonomousSystem)
        autonomous_system, created = AutonomousSystem.objects.get_or_create(asn=asn, defaults=fields)
        if created:
            autonomous_system.tags.add(self.tag)
        return autonomous_system

    def _instance(self, device_name, asn):
        """Create the BGP process of a device."""
        device = Device.objects.get(name=device_name)
        return self._save(
            BGPRoutingInstance,
            device=device,
            autonomous_system=self._autonomous_system(asn),
            router_id=device.primary_ip4,
            status=self.get_status("Active", BGPRoutingInstance),
        )

    def _save(self, model, **fields):
        """Create and tag an object after validating it, as the user interface does."""
        obj = model(**fields)
        obj.validated_save()
        obj.tags.add(self.tag)
        return obj

    @staticmethod
    def _fabric_end(instance):
        """Return an endpoint that gets its address and address families from a peer group."""
        group, created = PeerGroup.objects.get_or_create(
            name="FABRIC", routing_instance=instance, defaults={"source_ip": instance.router_id}
        )
        if created:
            for family in (AFISAFIChoices.AFI_IPV4_UNICAST, AFISAFIChoices.AFI_L2_EVPN):
                PeerGroupAddressFamily.objects.create(peer_group=group, afi_safi=family)
        return {"routing_instance": instance, "peer_group": group}

    @staticmethod
    def _wan_address(instance):
        """Return the address of a border router on the link to the other site."""
        return IPAddress.objects.net_host_contained("172.16.0.0/24").get(interfaces__device=instance.device)

    def _transit(self, border, name, asn, network, offset):  # pylint: disable=too-many-arguments
        """Connect a border router to an internet provider."""
        provider, created = Provider.objects.get_or_create(name=name)
        if created:
            provider.tags.add(self.tag)
        prefix, created = Prefix.objects.get_or_create(
            prefix=network,
            namespace=Namespace.objects.get(name="Global"),
            defaults={"status": self.get_status("Active", Prefix)},
        )
        if created:
            prefix.tags.add(self.tag)

        network = network.removesuffix("0/24")
        remote, local = (self._address(f"{network}{offset + host}/31", prefix) for host in (0, 1))
        interface = Interface.objects.get(device=border.device, name=TRANSIT_INTERFACE)
        IPAddressToInterface.objects.get_or_create(ip_address=local, interface=interface)
        self._peer(
            {"routing_instance": border, "source_ip": local},
            {"autonomous_system": self._autonomous_system(asn, provider=provider), "source_ip": remote},
        )

    def _address(self, address, prefix):
        ip_address, created = IPAddress.objects.get_or_create(
            address=address, parent=prefix, defaults={"status": self.get_status("Active", IPAddress)}
        )
        if created:
            ip_address.tags.add(self.tag)
        return ip_address

    def _peer(self, local, remote, status="Active"):
        """Create a session between two endpoints."""
        peering = Peering.objects.create(status=self.get_status(status, Peering))
        for fields in (local, remote):
            endpoint = self._save(PeerEndpoint, peering=peering, **fields)
            if "peer_group" not in fields:
                PeerEndpointAddressFamily.objects.create(
                    peer_endpoint=endpoint, afi_safi=AFISAFIChoices.AFI_IPV4_UNICAST
                )
        peering.update_peers()
        self.count += 1
