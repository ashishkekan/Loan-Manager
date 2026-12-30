import hashlib
import uuid
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core import signing
from django.db import transaction
from django.db.models import DecimalField, F, Sum
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, ListView, TemplateView

from accounts.models import Profile
from loans.models import Investment, Loan, LoanDocument
from marketplace.forms import InvestForm, ProfileSetupForm


class SetupProfileView(LoginRequiredMixin, CreateView):
    model = Profile
    form_class = ProfileSetupForm
    template_name = "marketplace/setup_profile.html"

    def get_object(self, queryset=None):
        return self.request.user.profile

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["instance"] = self.request.user.profile
        return kwargs

    def form_valid(self, form):
        messages.success(
            self.request, "Profile updated! You can now access the marketplace."
        )
        return super().form_valid(form)

    def get_success_url(self):
        if self.request.POST.get("role") == "lender":
            return reverse_lazy("marketplace")
        return reverse_lazy("create_loan")


class MarketplaceView(LoginRequiredMixin, ListView):
    model = Loan
    template_name = "marketplace/marketplace.html"
    context_object_name = "opportunities"
    paginate_by = 9

    def get_queryset(self):
        queryset = Loan.objects.filter(is_public=True, status="active").order_by(
            "-interest_rate"
        )
        loan_type = self.request.GET.get("loan_type")
        min_rate = self.request.GET.get("min_rate")
        max_tenure = self.request.GET.get("max_tenure")
        if loan_type:
            queryset = queryset.filter(loan_type=loan_type)
        if min_rate:
            try:
                queryset = queryset.filter(interest_rate__gte=min_rate)
            except (TypeError, ValueError):
                pass
        if max_tenure:
            try:
                queryset = queryset.filter(tenure_years__lte=max_tenure)
            except (TypeError, ValueError):
                pass
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        profile = self.request.user.profile
        context["is_lender"] = profile.role == "lender" and profile.kyc_verified
        context["profile_complete"] = profile.role != "guest"
        context["loan_types"] = Loan.LOAN_TYPE_CHOICES
        for loan in context["opportunities"]:
            loan.confirmation = signing.dumps(
                {
                    "loan": loan.pk,
                    "user": self.request.user.pk,
                    "nonce": uuid.uuid4().hex,
                },
                salt="investment",
            )
        return context


@login_required
@require_POST
def invest_in_loan(request, loan_id):
    token = request.POST.get("confirmation", "")
    try:
        data = signing.loads(token, salt="investment", max_age=86400)
        if data["loan"] != loan_id or data["user"] != request.user.pk:
            raise ValueError("Invalid investment confirmation.")
        key = hashlib.sha256(token.encode()).hexdigest()
        form = InvestForm(request.POST)
        if not form.is_valid():
            raise ValueError("Enter a valid positive investment amount.")
        amount = form.cleaned_data["amount"]
        with transaction.atomic():
            loan = get_object_or_404(
                Loan.objects.select_for_update(), pk=loan_id, is_public=True
            )
            profile = Profile.objects.select_for_update().get(user=request.user)
            if Investment.objects.filter(request_key=key, lender=request.user).exists():
                messages.info(request, "This investment is already recorded.")
                return redirect("marketplace")
            if profile.role != "lender" or not profile.kyc_verified:
                raise ValueError("Complete lender verification before investing.")
            if loan.user_id == request.user.pk or loan.status != "active":
                raise ValueError("This loan is not eligible for investment.")
            if (
                amount <= 0
                or amount > loan.amount - loan.funded_amount
                or amount > profile.available_funds
            ):
                raise ValueError(
                    "Amount exceeds available funds or remaining funding capacity."
                )
            Investment.objects.create(
                loan=loan, lender=request.user, amount=amount, request_key=key
            )
            loan.funded_amount += amount
            loan.save(update_fields=["funded_amount"])
            profile.available_funds -= amount
            profile.save(update_fields=["available_funds"])
        messages.success(
            request,
            "Investment recorded against your available platform funds. No bank transfer was initiated.",
        )
    except (signing.BadSignature, ValueError, KeyError) as exc:
        messages.error(
            request,
            (
                str(exc)
                if isinstance(exc, ValueError)
                else "Confirmation expired. Refresh the marketplace."
            ),
        )
    return redirect("marketplace")


@login_required
def investor_portfolio(request):
    investments = request.user.investments.select_related("loan").prefetch_related(
        "payouts"
    )
    total_principal = sum((item.amount for item in investments), 0)
    total_scheduled = sum(
        (p.amount for item in investments for p in item.payouts.all()), 0
    )
    return render(
        request,
        "marketplace/investor_portfolio.html",
        {
            "investments": investments,
            "total_principal": total_principal,
            "total_scheduled": total_scheduled,
        },
    )


@login_required
@require_POST
def cancel_investment(request, investment_id):
    with transaction.atomic():
        investment = get_object_or_404(
            Investment.objects.select_for_update(),
            pk=investment_id,
            lender=request.user,
            status="active",
        )
        if investment.payouts.filter(status__in=["paid", "scheduled"]).exists():
            messages.error(
                request,
                "This investment already has payout activity and cannot be cancelled.",
            )
            return redirect("investor_portfolio")
        profile = Profile.objects.select_for_update().get(user=request.user)
        profile.available_funds += investment.amount
        profile.save(update_fields=["available_funds"])
        investment.loan.funded_amount = max(
            Decimal("0"), investment.loan.funded_amount - investment.amount
        )
        investment.loan.save(update_fields=["funded_amount"])
        investment.status = "returned"
        investment.save(update_fields=["status"])
    messages.success(
        request, "Investment cancelled and funds returned to platform balance."
    )
    return redirect("investor_portfolio")
