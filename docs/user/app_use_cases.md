# Using the App

This document describes common use-cases and scenarios for this App.

## General Usage

## Use-cases and common workflows

### Working with the Diagram

The toolbar finds nodes by name, switches between an organic and a hierarchical layout, zooms, and reloads the topology without moving its nodes. Double-click a node or link to open it in Nautobot.

**Add Device** adds a device that the filters leave out. It can also create a new device, and a cable between it and another device, if the user has permission to add them. Added devices become part of the address of the page and of saved views. To remove one, use the **Also show** filter.

### Saved Views

A saved view stores the filters and layers of a topology together with the positions of its nodes. Choose **Save as View** on the topology page to create one, and **Topology > Saved Views** to open, edit or delete them.

Nodes that are moved stay in place if the app's `allow_coordinates_saving` setting is enabled, the **Save Coordinates** option is on, and the user has permission to change topology views. The positions are saved in the view that is open. Without one, they are saved in the shared view named `default`.

### Power

The **Show Power** layer follows the power of the selected devices back to its source: from their power ports over PDUs and UPSs to the power feeds, and from panel to panel up to the utility or generator. Arrows point in the direction of the power flow.

Power feeds connect panels through their **destination panel**. A UPS can be a power panel of the type UPS or a device with power ports and outlets.

`nautobot-server populate_topology_demo` creates an example of both. Use `--no-power` to leave out the power data.

### BGP

The **Show BGP Sessions** layer draws the peerings of the [BGP Models app](https://docs.nautobot.com/projects/bgp-models/en/latest/). The option only appears if that app is installed and enabled.

| Line | Meaning |
| ---- | ------- |
| Purple dashes | eBGP session, or one whose type is unknown because the user may not view the AS numbers |
| Green dashes | iBGP session |
| Gray dashes | Session that is disabled at one end or both |

The tooltip of a session shows the address or interface and the AS number of both ends, the status of the peering and its address families. This includes what an endpoint inherits from its peer group, peer group template or routing instance. Clicking the session opens the peering.

A peer without a routing instance, such as an internet provider, appears as its autonomous system. All sessions to the same autonomous system lead to the same icon.

Sessions to devices outside of the filter appear if **Show Neighbors** is on. These can be devices that are not directly connected, such as route reflectors.

Users need permission to view peerings, peer endpoints, BGP routing instances and autonomous systems. Without permission to view IP addresses, interfaces or address families, only the tooltip is shorter.

`nautobot-server populate_topology_demo` creates BGP sessions if the BGP Models app is installed. Use `--no-bgp` to leave them out.

## Screenshots

!!! warning "Developer Note - Remove Me!"
    Ideally captures every view exposed by the App. Should include a relevant dataset.
