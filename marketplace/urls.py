from django.urls import path

from marketplace.views import (
    MarketplaceView,
    SetupProfileView,
    cancel_investment,
    invest_in_loan,
    investor_portfolio,
)

urlpatterns = [
    path("profile/setup/", SetupProfileView.as_view(), name="setup_profile"),
    path("marketplace/", MarketplaceView.as_view(), name="marketplace"),
    path("marketplace/portfolio/", investor_portfolio, name="investor_portfolio"),
    path(
        "marketplace/investments/<int:investment_id>/cancel/",
        cancel_investment,
        name="cancel_investment",
    ),
    path("loans/<int:loan_id>/invest/", invest_in_loan, name="invest_in_loan"),
]
