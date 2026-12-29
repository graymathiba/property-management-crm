from rest_framework.routers import DefaultRouter

from apps.leasing.views import InvoiceViewSet, LeaseViewSet, PaymentViewSet

router = DefaultRouter()
router.register("leases", LeaseViewSet, basename="lease")
router.register("invoices", InvoiceViewSet, basename="invoice")
router.register("payments", PaymentViewSet, basename="payment")

urlpatterns = router.urls