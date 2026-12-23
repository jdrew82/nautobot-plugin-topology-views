# Using the App

This document describes common use-cases and scenarios for this App.

## General Usage

## Use-cases and common workflows

### Saved Views

A saved view stores the filters and layers of a topology together with the positions of its nodes. Choose **Save as View** on the topology page to create one, and **Topology > Saved Views** to open, edit or delete them.

Nodes that are moved stay in place if the app's `allow_coordinates_saving` setting is enabled, the **Save Coordinates** option is on, and the user has permission to change topology views. The positions are saved in the view that is open. Without one, they are saved in the shared view named `default`.

### Power

The **Show Power** layer follows the power of the selected devices back to its source: from their power ports over PDUs and UPSs to the power feeds, and from panel to panel up to the utility or generator. Arrows point in the direction of the power flow.

Power feeds connect panels through their **destination panel**. A UPS can be a power panel of the type UPS or a device with power ports and outlets.

`nautobot-server populate_topology_demo` creates an example of both. Use `--no-power` to leave out the power data.

## Screenshots

!!! warning "Developer Note - Remove Me!"
    Ideally captures every view exposed by the App. Should include a relevant dataset.
