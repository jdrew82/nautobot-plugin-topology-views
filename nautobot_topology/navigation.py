"""Navigation menu definitions for nautobot_topology."""

from nautobot.core.apps import NavMenuAddButton, NavMenuGroup, NavMenuItem, NavMenuTab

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
                    NavMenuItem(
                        link="plugins:nautobot_topology:topologyview_list",
                        name="Saved Views",
                        buttons=(
                            NavMenuAddButton(
                                link="plugins:nautobot_topology:topologyview_add",
                                permissions=["nautobot_topology.add_topologyview"],
                            ),
                        ),
                        permissions=["nautobot_topology.view_topologyview"],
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
                        permissions=[
                            "dcim.view_location",
                            "nautobot_topology.view_roleimage",
                            "nautobot_topology.add_roleimage",
                            "nautobot_topology.change_roleimage",
                        ],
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
