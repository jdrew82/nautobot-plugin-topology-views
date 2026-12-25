"""Finds out which optional Apps are installed."""

from django.apps import apps

HAS_BGP_MODELS = apps.is_installed("nautobot_bgp_models")

# The node type for BGP peers without a device
AutonomousSystem = apps.get_model("nautobot_bgp_models", "AutonomousSystem") if HAS_BGP_MODELS else None
