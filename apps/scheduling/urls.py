from rest_framework.routers import DefaultRouter

from apps.scheduling.views import AppointmentViewSet

router = DefaultRouter()
router.register("appointments", AppointmentViewSet, basename="appointment")

urlpatterns = router.urls