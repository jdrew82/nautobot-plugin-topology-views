"""Navigation menu definitions for nautobot_topology."""

from nautobot.core.apps import NavMenuAddButton, NavMenuGroup, NavMenuImportButton, NavMenuItem, NavMenuTab

menu_items = (
    NavMenuTab(
        name="Topology",
        weight=1000,
        groups=(
            NavMenuGroup(
                name="TOPOLOGY",
                weight=100,
                items=(
                    NavMenuItem(
                        link="plugins:nautobot_topology:home",
                        name="Topology",
                        permissions=["dcim.view_location", "dcim.view_device"],
                    ),
                ),
            ),
            NavMenuGroup(
                name="COORDINATES",
                weight=200,
                items=(
                    NavMenuItem(
                        link="plugins:nautobot_topology:coordinategroup_list",
                        name="Coordinate Groups",
                        buttons=(
                            NavMenuAddButton(
                                link="plugins:nautobot_topology:coordinategroup_add",
                                permissions=["nautobot_topology.add_coordinategroup"],
                            ),
                            NavMenuImportButton(
                                link="plugins:nautobot_topology:coordinategroup_import",
                                permissions=["nautobot_topology.add_coordinategroup"],
                            ),
                        ),
                        permissions=["nautobot_topology.view_coordinategroup"],
                    ),
                    NavMenuItem(
                        link="plugins:nautobot_topology:coordinate_list",
                        name="Device Coordinates",
                        buttons=(
                            NavMenuAddButton(
                                link="plugins:nautobot_topology:coordinate_add",
                                permissions=["nautobot_topology.add_coordinate"],
                            ),
                            NavMenuImportButton(
                                link="plugins:nautobot_topology:coordinate_import",
                                permissions=["nautobot_topology.add_coordinate"],
                            ),
                        ),
                        permissions=["nautobot_topology.view_coordinate"],
                    ),
                    NavMenuItem(
                        link="plugins:nautobot_topology:powerfeedcoordinate_list",
                        name="Power Feed Coordinates",
                        buttons=(
                            NavMenuAddButton(
                                link="plugins:nautobot_topology:powerfeedcoordinate_add",
                                permissions=["nautobot_topology.add_coordinate"],
                            ),
                            NavMenuImportButton(
                                link="plugins:nautobot_topology:powerfeedcoordinate_import",
                                permissions=["nautobot_topology.add_coordinate"],
                            ),
                        ),
                        permissions=["nautobot_topology.view_coordinate"],
                    ),
                    NavMenuItem(
                        link="plugins:nautobot_topology:powerpanelcoordinate_list",
                        name="Power Panel Coordinates",
                        buttons=(
                            NavMenuAddButton(
                                link="plugins:nautobot_topology:powerpanelcoordinate_add",
                                permissions=["nautobot_topology.add_coordinate"],
                            ),
                            NavMenuImportButton(
                                link="plugins:nautobot_topology:powerpanelcoordinate_import",
                                permissions=["nautobot_topology.add_coordinate"],
                            ),
                        ),
                        permissions=["nautobot_topology.view_coordinate"],
                    ),
                    NavMenuItem(
                        link="plugins:nautobot_topology:circuitcoordinate_list",
                        name="Circuit Coordinates",
                        buttons=(
                            NavMenuAddButton(
                                link="plugins:nautobot_topology:circuitcoordinate_add",
                                permissions=["nautobot_topology.add_coordinate"],
                            ),
                            NavMenuImportButton(
                                link="plugins:nautobot_topology:circuitcoordinate_import",
                                permissions=["nautobot_topology.add_coordinate"],
                            ),
                        ),
                        permissions=["nautobot_topology.view_coordinate"],
                    ),
                ),
            ),
            NavMenuGroup(
                name="PREFERENCES",
                weight=300,
                items=(
                    NavMenuItem(
                        link="plugins:nautobot_topology:images",
                        name="Images",
                        permissions=["dcim.view_location", "dcim.view_devicerole"],
                    ),
                    NavMenuItem(
                        link="plugins:nautobot_topology:individualoptions",
                        name="Individual Options",
                        permissions=["nautobot_topology.change_individualoptions"],
                    ),
                ),
            ),
        ),
    ),
)
