from django.urls import path

from dashboard.views import (
    AdminUsersView,
    DashboardView,
    collection_calendar,
    dashboard_export,
    dashboard_refresh,
    delete_dashboard_filter,
    save_dashboard_filter,
    company_switch,
    branch_target_dashboard,
)
from dashboard.accounting_views import (
    accounting_dashboard,
    create_bank_transaction,
    create_journal_entry,
    create_tax_entry,
    generate_incentives,
    incentive_export,
    import_bank_statement,
    match_bank_transaction,
    update_incentive,
)

urlpatterns = [
    path("dashboard/", DashboardView.as_view(), name="dashboard"),
    path("users/", AdminUsersView.as_view(), name="admin_users"),
    path(
        "dashboard/filters/save/", save_dashboard_filter, name="save_dashboard_filter"
    ),
    path(
        "dashboard/filters/<int:pk>/delete/",
        delete_dashboard_filter,
        name="delete_dashboard_filter",
    ),
    path(
        "dashboard/export/<str:export_format>/",
        dashboard_export,
        name="dashboard_export",
    ),
    path("dashboard/refresh/", dashboard_refresh, name="dashboard_refresh"),
    path("dashboard/company-switch/", company_switch, name="company_switch"),
    path(
        "dashboard/branch-targets/",
        branch_target_dashboard,
        name="branch_target_dashboard",
    ),
    path("accounting/", accounting_dashboard, name="accounting_dashboard"),
    path(
        "accounting/journal/create/", create_journal_entry, name="create_journal_entry"
    ),
    path(
        "accounting/bank/create/",
        create_bank_transaction,
        name="create_bank_transaction",
    ),
    path(
        "accounting/bank/import/", import_bank_statement, name="import_bank_statement"
    ),
    path(
        "accounting/bank/<int:transaction_id>/match/",
        match_bank_transaction,
        name="match_bank_transaction",
    ),
    path("accounting/tax/create/", create_tax_entry, name="create_tax_entry"),
    path(
        "accounting/incentives/generate/",
        generate_incentives,
        name="generate_incentives",
    ),
    path(
        "accounting/incentives/<int:incentive_id>/update/",
        update_incentive,
        name="update_incentive",
    ),
    path("accounting/incentives/export/", incentive_export, name="incentive_export"),
    path(
        "dashboard/collection-calendar/",
        collection_calendar,
        name="collection_calendar",
    ),
]
