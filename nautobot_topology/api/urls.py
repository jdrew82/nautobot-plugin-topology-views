"""REST API URL definitions for nautobot_topology."""

from nautobot.core.api.routers import OrderedDefaultRouter

from nautobot_topology.api import views

router = OrderedDefaultRouter()

router.register("views", views.TopologyViewViewSet)
router.register("save-coords", views.SaveCoordsViewSet, basename="savecoords")
router.register("images", views.SaveRoleImageViewSet)
router.register("xml-export", views.ExportTopoToXML, basename="xmlexport")
router.register("topology-data", views.TopologyDataViewSet, basename="topologydata")

urlpatterns = router.urls
