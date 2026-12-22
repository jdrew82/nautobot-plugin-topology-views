"""Plugin declaration for nautobot_topology."""

from importlib import metadata

from nautobot.extras.plugins import NautobotAppConfig

__version__ = metadata.version(__name__)


class NautobotTopologyConfig(NautobotAppConfig):
    """Plugin configuration for the nautobot_topology plugin."""

    name = "nautobot_topology"
    verbose_name = "Nautobot Topology"
    description = "A Nautobot App for rendering network topologies."
    version = __version__
    author = "Justin Drew"
    author_email = "info@networktocode.com"
    base_url = "topology"
    required_settings = []
    default_settings = {
        "allow_coordinates_saving": False,
        "always_save_coordinates": False,
    }
    caching_config = {}
    searchable_models = ["coordinate", "coordinategroup"]


config = NautobotTopologyConfig  # pylint:disable=invalid-name
