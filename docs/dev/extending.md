# Extending the App

Extending the application is welcome, however it is best to open an issue first, to ensure that a PR would be accepted and makes sense in terms of features and design.

## Adding a Topology Layer

Each layer of the topology comes from a provider in `nautobot_topology/graph/providers.py`. A provider adds nodes and edges to the graph as references to Nautobot objects. It does not deal with names, icons, positions or the browser.

```python
class OspfProvider(Provider):
    """OSPF adjacencies between devices."""

    flag = "show_ospf"

    def collect(self, graph):
        for local_id, remote_id in ...:
            graph.add_edge(
                Edge("ospf", Endpoint(NodeRef(Device, local_id)), Endpoint(NodeRef(Device, remote_id)))
            )
```

1. Add the class to `PROVIDERS`.
2. Add its flag to `DISPLAY_FLAGS` in `nautobot_topology/utils.py`, to `DeviceFilterForm` and `IndividualOptionsForm`, and as a field to `IndividualOptions`.
3. Give its edge kind a title and style in `nautobot_topology/graph/render.py`. For a new type of node, also add it to `NODE_TYPES` in `nautobot_topology/graph/service.py`, and its label and details to the renderer.
4. Implement `neighbors()` if the "show neighbors" option should follow the layer's links.

### Layers from Other Apps

A layer can read the models of another App without requiring it. `nautobot_topology/graph/optional.py` finds out what is installed. The provider in `nautobot_topology/graph/bgp.py`, its node type and its options are only registered if the BGP Models app is. `IndividualOptions` always has the field, so that the migrations do not depend on what is installed.

`tests/test_bgp.py` starts Nautobot without the BGP Models app to check that nothing else needs it.

### Permissions

The graph service loads every node through the user's object permissions and drops edges that lead to a hidden node. A provider must do the same for anything else that it reveals, such as port names or the link of an edge. Use `self.context.viewable(Model)` instead of `Model.objects`.

### Nautobot Versions

Nautobot 3.2 changed how cables are stored. Code that reads the ends of a cable belongs in `nautobot_topology/graph/cabling.py`, which hides the difference.
