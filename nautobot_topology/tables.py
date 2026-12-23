"""Table definitions for nautobot_topology."""

import django_tables2 as tables
from nautobot.apps.tables import BaseTable, ButtonsColumn, TagColumn, ToggleColumn

from nautobot_topology.models import TopologyView


class TopologyViewTable(BaseTable):
    """Table for displaying TopologyView objects."""

    pk = ToggleColumn()
    name = tables.Column(linkify=True)
    topology = tables.Column(
        accessor="pk", linkify=lambda record: record.get_topology_url(), orderable=False, verbose_name="Topology"
    )
    saved_positions = tables.Column(orderable=False)
    tags = TagColumn()
    actions = ButtonsColumn(TopologyView)

    class Meta(BaseTable.Meta):  # pylint: disable=too-few-public-methods
        """Table configuration."""

        model = TopologyView
        fields = ("pk", "name", "topology", "description", "query", "saved_positions", "tags", "actions")
        default_columns = ("pk", "name", "topology", "description", "saved_positions", "actions")

    def render_topology(self):
        """Return the text of the link that opens the view."""
        return "Open"
