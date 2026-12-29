"""REST endpoints for Leases, Invoices and Payments.

- /api/v1/leases/                         list / create (manager+admin)
- /api/v1/leases/{id}/                    detail / update
- /api/v1/leases/{id}/invoices/           list invoices | POST generate monthly
- /api/v1/leases/{id}/activate/           POST activate lease
- /api/v1/leases/{id}/terminate/          POST terminate lease
- /api/v1/leases/{id}/renew/              POST renew lease
- /api/v1/invoices/                       list (role-scoped)
- /api/v1/invoices/{id}/payments/         list payments
- /api/v1/invoices/{id}/pay/              POST record manual payment
- /api/v1/invoices/{id}/checkout/         POST initialize gateway checkout
- /api/v1/invoices/{id}/issue/            POST issue a draft invoice
- /api/v1/payments/                       list payments (role-scoped)
- /api/v1/payments/webhook/{reference}/   POST gateway callback
"""
from rest_framework import exceptions
from rest_framework.decorators import action
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.permissions import IsAuthenticated

from apps.core.exceptions import PermissionDeniedError
from apps.core.permissions import ReadOnlyOrPrivileged
from apps.core.responses import created, ok
from apps.core.views import EnvelopeModelViewSet
from apps.leasing.models import Invoice, InvoiceStatus, Lease, LeaseStatus, Payment
from apps.leasing.serializers import (
    CheckoutSerializer,
    GenerateInvoicesSerializer,
    InvoiceSerializer,
    LeaseSerializer,
    PaymentSerializer,
    RecordPaymentSerializer,
)
from apps.leasing.services import InvoiceService, LeaseService, PaymentService


class LeaseViewSet(EnvelopeModelViewSet):
    queryset = Lease.objects.all()
    permission_classes = [ReadOnlyOrPrivileged]
    filter_backends = [SearchFilter, OrderingFilter]
    search_fields = ("unit__unit_number", "unit__property__name", "tenant__user__name")
    ordering_fields = ("start_date", "end_date", "rent_amount", "created_at")
    http_method_names = ["get", "post", "patch", "head", "options"]

    def get_queryset(self):
        qs = LeaseService.visible_queryset(self.request.user)
        status_param = self.request.query_params.get("status")
        if status_param:
            qs = qs.filter(status=status_param)
        return qs

    def get_serializer_class(self):
        return LeaseSerializer

    def get_object(self):
        return LeaseService.get_lease(self.request.user, self.kwargs["pk"])

    def create(self, request, *args, **kwargs):
        serializer = LeaseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        lease = LeaseService.create_lease(request.user, dict(serializer.validated_data))
        return created(LeaseSerializer(lease).data)

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        serializer = LeaseSerializer(
            instance, data=request.data, partial=partial
        )
        serializer.is_valid(raise_exception=True)
        lease = LeaseService.update_lease(
            request.user, instance, dict(serializer.validated_data)
        )
        return ok(LeaseSerializer(lease).data)

    def destroy(self, request, *args, **kwargs):
        raise exceptions.MethodNotAllowed(
            "DELETE", detail="Leases are never deleted; terminate them instead."
        )

    @action(detail=True, methods=["get", "post"], url_path="invoices")
    def invoices(self, request, pk=None):
        lease = self.get_object()
        if request.method == "GET":
            qs = InvoiceService.visible_queryset(request.user).filter(lease=lease)
            return ok(InvoiceSerializer(qs, many=True).data)
        serializer = GenerateInvoicesSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        generated = InvoiceService.generate_monthly(
            request.user, lease, serializer.validated_data.get("through")
        )
        return created(InvoiceSerializer(generated, many=True).data)

    def _transition(self, request, status):
        lease = self.get_object()
        lease = LeaseService.change_status(request.user, lease, status)
        return ok(LeaseSerializer(lease).data)

    @action(detail=True, methods=["post"])
    def activate(self, request, pk=None):
        return self._transition(request, LeaseStatus.ACTIVE)

    @action(detail=True, methods=["post"])
    def terminate(self, request, pk=None):
        return self._transition(request, LeaseStatus.TERMINATED)

    @action(detail=True, methods=["post"])
    def expire(self, request, pk=None):
        return self._transition(request, LeaseStatus.EXPIRED)

    @action(detail=True, methods=["post"])
    def renew(self, request, pk=None):
        lease = self.get_object()
        months = int(request.data.get("months", 12))
        new_rent = request.data.get("rent_amount")
        renewal = LeaseService.renew(request.user, lease, months, new_rent)
        return created(LeaseSerializer(renewal).data)


class InvoiceViewSet(EnvelopeModelViewSet):
    queryset = Invoice.objects.all()
    serializer_class = InvoiceSerializer
    permission_classes = [ReadOnlyOrPrivileged]
    filter_backends = [SearchFilter, OrderingFilter]
    search_fields = ("description", "tenant__user__name")
    ordering_fields = ("due_date", "amount", "created_at")
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        qs = InvoiceService.visible_queryset(self.request.user)
        status_param = self.request.query_params.get("status")
        if status_param:
            qs = qs.filter(status=status_param)
        return qs

    def get_permissions(self):
        # Tenants settle their own invoices; ownership is enforced in the service.
        if self.action in ("payments", "pay", "checkout") and self.request.method == "POST":
            return [IsAuthenticated()]
        return super().get_permissions()

    def get_object(self):
        return InvoiceService.get_invoice(self.request.user, self.kwargs["pk"])

    def create(self, request, *args, **kwargs):
        raise exceptions.MethodNotAllowed(
            "POST", detail="Invoices are generated from leases."
        )

    @action(detail=True, methods=["post"])
    def issue(self, request, pk=None):
        invoice = self.get_object()
        if not InvoiceService.can_manage(request.user, invoice):
            raise PermissionDeniedError("You cannot issue this invoice.")
        invoice = InvoiceService.issue(invoice)
        return ok(InvoiceSerializer(invoice).data)

    @action(detail=True, methods=["get", "post"], url_path="payments")
    def payments(self, request, pk=None):
        invoice = self.get_object()
        if request.method == "GET":
            qs = PaymentService.visible_queryset(request.user).filter(invoice=invoice)
            return ok(PaymentSerializer(qs, many=True).data)
        serializer = RecordPaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payment = PaymentService.record_payment(
            request.user, invoice, **serializer.validated_data
        )
        return created(PaymentSerializer(payment).data)

    @action(detail=True, methods=["post"], url_path="pay")
    def pay(self, request, pk=None):
        """Alias for recording a manual payment against the balance."""
        return self.payments(request, pk=pk)

    @action(detail=True, methods=["post"])
    def checkout(self, request, pk=None):
        invoice = self.get_object()
        serializer = CheckoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = PaymentService.initialize_checkout(
            request.user, invoice, **serializer.validated_data
        )
        return created(result)


class PaymentViewSet(EnvelopeModelViewSet):
    queryset = Payment.objects.all()
    permission_classes = [IsAuthenticated]
    filter_backends = [SearchFilter, OrderingFilter]
    search_fields = ("reference", "gateway")
    ordering_fields = ("payment_date", "amount")
    http_method_names = ["get", "post", "head", "options"]
    serializer_class = PaymentSerializer

    def get_queryset(self):
        qs = PaymentService.visible_queryset(self.request.user)
        status_param = self.request.query_params.get("status")
        if status_param:
            qs = qs.filter(status=status_param)
        return qs

    def create(self, request, *args, **kwargs):
        raise exceptions.MethodNotAllowed(
            "POST", detail="Record payments via POST /api/v1/invoices/{id}/payments/."
        )

    @action(
        detail=False,
        methods=["post"],
        url_path=r"webhook/(?P<reference>[^/.]+)",
        permission_classes=[],
    )
    def webhook(self, request, reference=None):
        payment = PaymentService.confirm_gateway_payment(reference, request.data)
        return ok(PaymentSerializer(payment).data)