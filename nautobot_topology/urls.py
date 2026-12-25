"""URL definitions for nautobot_topology."""

from django.urls import path
from nautobot.apps.urls import NautobotUIViewSetRouter

from nautobot_topology import views

router = NautobotUIViewSetRouter()
router.register("views", views.TopologyViewUIViewSet)

urlpatterns = [
    path("topology/", views.TopologyHomeView.as_view(), name="home"),
    path("images/", views.TopologyImagesView.as_view(), name="images"),
    path("individualoptions/", views.TopologyIndividualOptionsView.as_view(), name="individualoptions"),
    *router.urls,
]
