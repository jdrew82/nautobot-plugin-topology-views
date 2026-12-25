"""Tests for saved views."""

from urllib.parse import parse_qs, urlsplit

from django.core.exceptions import ValidationError
from django.urls import reverse
from nautobot.apps.testing import APIViewTestCases, TestCase, ViewTestCases

from nautobot_topology.models import TopologyView
from nautobot_topology.tests.base import TopologyTestCase


def create_views():
    """Create the saved views that Nautobot's generic tests need."""
    for number in range(1, 4):
        TopologyView.objects.create(name=f"View {number}", description="Before", query="show_cables=on")


class TopologyViewModelTest(TestCase):
    """Validation of saved views."""

    def test_query_is_normalized(self):
        """A pasted address is reduced to the parameters that describe the topology."""
        for value in (
            "show_cables=on&location=A&location=B",
            " https://nautobot/plugins/topology/topology/?show_cables=on&q=&view=5&location=A&location=B&draw_init=true ",
        ):
            view = TopologyView(name="A", query=value)
            view.full_clean()
            self.assertEqual(view.query, "show_cables=on&location=A&location=B")

    def test_positions_are_validated(self):
        """Positions must be pairs of integers."""
        TopologyView(name="A", positions={"dcim.device:1": [1, -2]}).full_clean()
        for positions in ([], {"a": 1}, {"a": [1]}, {"a": [1, "2"]}, {"a": [1, None]}, {"a": [True, 1]}):
            with self.subTest(positions=positions), self.assertRaises(ValidationError):
                TopologyView(name="A", positions=positions).full_clean()


class TopologyViewUITest(ViewTestCases.PrimaryObjectViewTestCase):  # pylint: disable=too-many-ancestors
    """Nautobot's generic tests of the pages for saved views."""

    model = TopologyView
    form_data = {"name": "New view", "description": "New", "query": "show_power=on"}
    bulk_edit_data = {"description": "After"}

    @classmethod
    def setUpTestData(cls):
        """Create saved views."""
        create_views()


class TopologyViewAPITest(APIViewTestCases.APIViewTestCase):  # pylint: disable=too-many-ancestors
    """Nautobot's generic tests of the REST API for saved views."""

    model = TopologyView
    bulk_update_data = {"description": "After"}
    create_data = [{"name": f"New {number}", "positions": {"dcim.device:1": [1, 2]}} for number in range(3)]
    choices_fields = []

    @classmethod
    def setUpTestData(cls):
        """Create saved views."""
        create_views()


class OpenAndSaveTest(TopologyTestCase):
    """Opening saved views on the topology page and saving the page as a view."""

    def setUp(self):
        """Allow the user to view and add saved views."""
        super().setUp()
        self.add_permissions("nautobot_topology.view_topologyview", "nautobot_topology.add_topologyview")

    def test_open(self):
        """Opening a view applies its filters and layers."""
        view = TopologyView.objects.create(name="NYC", query="location=NYC-DC1&show_unconnected=on")
        detail = self.client.get(view.get_absolute_url())
        self.assertContains(detail, view.get_topology_url())
        response = self.client.get(view.get_topology_url(), follow=True)
        self.assertEqual(len(self.page_graph(response)["nodes"]), 8)
        self.assertEqual(self.page_graph(response)["view"], str(view.pk))

    def test_open_without_query(self):
        """A view that only holds positions can be opened too."""
        view = TopologyView.objects.create(name="Empty")
        self.assertHttpStatus(self.client.get(view.get_topology_url()), 200)

    def test_open_unknown(self):
        """Hidden, missing and malformed views are not found."""
        hidden = TopologyView.objects.create(name="Hidden")
        self.remove_permissions("nautobot_topology.view_topologyview")
        for value in (hidden.pk, "00000000-0000-4000-8000-000000000001", "default"):
            for params in ({}, {"show_cables": "on"}):
                with self.subTest(view=value, params=params):
                    response = self.client.get(reverse(self.home_url), {"view": value, **params})
                    self.assertHttpStatus(response, 404)

    def test_save_as_view(self):
        """The page can be saved as a view with its filters, layers and positions."""
        source = TopologyView.objects.create(name="Source", positions={"dcim.device:1": [1, 2]})
        params = {"location": "NYC-DC1", "show_cables": "on", "view": source.pk}
        url = self.client.get(reverse(self.home_url), params).context["save_as_view_url"]
        self.assertHttpStatus(self.client.get(url), 200)
        initial = {name: values[0] for name, values in parse_qs(urlsplit(url).query).items()}
        self.assertEqual(initial, {"query": "location=NYC-DC1&show_cables=on", "copy_positions_from": str(source.pk)})
        self.assertHttpStatus(self.client.post(urlsplit(url).path, {"name": "Copy", **initial}), 302)
        copy = TopologyView.objects.get(name="Copy")
        self.assertEqual((copy.query, copy.positions), (initial["query"], source.positions))

    def test_cannot_copy_hidden_view(self):
        """Positions of a view that the user may not view cannot be copied."""
        source = TopologyView.objects.create(name="Source", positions={"dcim.device:1": [1, 2]})
        self.remove_permissions("nautobot_topology.view_topologyview")
        url = reverse("plugins:nautobot_topology:topologyview_add")
        self.client.post(url, {"name": "Copy", "copy_positions_from": source.pk})
        self.assertFalse(TopologyView.objects.filter(name="Copy").exists())
