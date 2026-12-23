# Extending the App

Extending the application is welcome, however it is best to open an issue first, to ensure that a PR would be accepted and makes sense in terms of features and design.

## Adding a Topology Layer

Each layer of the topology comes from a provider in `nautobot_topology/graph/providers.py`. A provider adds nodes and edges to the graph as references to Nautobot objects. It does not deal with names, icons, positions or the browser.

```python
class BgpProvider(Provider):
    """BGP sessions between devices."""

    flag = "show_bgp"

    def collect(self, graph):
        for local_id, remote_id in ...:
            graph.add_edge(
                Edge("bgp", Endpoint(NodeRef(Device, local_id)), Endpoint(NodeRef(Device, remote_id)))
            )
```

1. Add the class to `PROVIDERS`.
2. Return its flag from `topology_request_flags()`, and add the matching option to the forms and to `IndividualOptions`.
3. Give its edge kind a title and style in `nautobot_topology/graph/render.py`. For a new type of node, also add it to `NODE_TYPES` in `nautobot_topology/graph/service.py`, and its label and details to the renderer.
4. Implement `neighbors()` if the "show neighbors" option should follow the layer's links.

### Permissions

The graph service loads every node through the user's object permissions and drops edges that lead to a hidden node. A provider must do the same for anything else that it reveals, such as port names or the link of an edge. Use `self.context.viewable(Model)` instead of `Model.objects`.

### Nautobot Versions

Nautobot 3.2 changed how cables are stored. Code that reads the ends of a cable belongs in `nautobot_topology/graph/cabling.py`, which hides the difference.
