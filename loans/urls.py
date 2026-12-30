"""URL routes for the loans app."""

from django.urls import path
from loans.themes import save_theme

from loans.report_views import admin_reports, export_admin_report
from loans.advanced_report_views import advanced_reports, export_advanced_report
from loans.restructuring_views import (
    create_writeoff,
    loan_restructure,
    restructuring_sanction_letter,
    review_loan_restructure,
    review_writeoff,
)
from loans.next_features_views import (
    create_field_visit,
    create_legal_case,
    create_repossession,
    mobile_dashboard,
    offline_collection_sync,
    refinance_request,
    review_refinance_request,
    review_topup_request,
    save_push_subscription,
    legal_recovery,
    topup_request,
)
from loans.loan_application_views import application_detail
from loans.servicing_views import (
    servicing_dashboard,
    bounce_payment,
    reverse_payment,
    create_interest_adjustment,
    closure_request,
    renewal_request,
    save_consent,
    loan_statement,
    payment_receipt,
    record_writeoff_recovery,
    save_allocation_rules,
)
from loans.views import (
    LoanCompareView,
    LoanCreateView,
    LoanDeleteView,
    LoanDetailView,
    LoanDisbursementCreateView,
    LoanDisbursementDeleteView,
    LoanDisbursementDetailView,
    LoanDisbursementListView,
    LoanDisbursementUpdateView,
    LoanListView,
    LoanUpdateView,
    activity_logs_dashboard,
    add_bank_account,
    add_note,
    admin_banks,
    close_loan,
    create_support_ticket,
    delete_bank_account,
    delete_document,
    delete_note,
    documents_dashboard,
    download_document,
    logout_all_devices,
    mark_all_notifications_read,
    mark_notification_read,
    notifications_dashboard,
    set_default_bank_account,
    settings_dashboard,
    support_dashboard,
    support_ticket_detail,
    update_appearance_preferences,
    update_notification_preferences,
    update_password,
    update_privacy_settings,
    update_profile,
    update_settings_theme,
    upload_document,
    view_document,
)

urlpatterns = [
    path("appearance/save/", save_theme, name="save_theme"),
    path("loans/", LoanListView.as_view(), name="loan_list"),
    path("loans/create/", LoanCreateView.as_view(), name="create_loan"),
    path("applications/new/", application_detail, name="loan_application_new"),
    path(
        "applications/<int:application_id>/",
        application_detail,
        name="loan_application_detail",
    ),
    path("loans/<int:loan_id>/servicing/", servicing_dashboard, name="loan_servicing"),
    path("payments/<int:payment_id>/bounce/", bounce_payment, name="bounce_payment"),
    path("payments/<int:payment_id>/reverse/", reverse_payment, name="reverse_payment"),
    path(
        "loans/<int:loan_id>/interest-adjustment/",
        create_interest_adjustment,
        name="create_interest_adjustment",
    ),
    path(
        "loans/<int:loan_id>/closure-request/", closure_request, name="closure_request"
    ),
    path(
        "loans/<int:loan_id>/renewal-request/", renewal_request, name="renewal_request"
    ),
    path("loans/<int:loan_id>/consent/", save_consent, name="save_consent"),
    path("loans/<int:loan_id>/statement.csv", loan_statement, name="loan_statement"),
    path(
        "payments/<int:payment_id>/receipt.pdf", payment_receipt, name="payment_receipt"
    ),
    path(
        "loans/<int:loan_id>/writeoff-recovery/",
        record_writeoff_recovery,
        name="record_writeoff_recovery",
    ),
    path(
        "loans/<int:loan_id>/allocation-rules/",
        save_allocation_rules,
        name="save_allocation_rules",
    ),
    path("loans/compare/", LoanCompareView.as_view(), name="loan_compare"),
    path("loans/<int:pk>/", LoanDetailView.as_view(), name="loan_detail"),
    path("loans/<int:pk>/delete/", LoanDeleteView.as_view(), name="delete_loan"),
    path("loan/<int:pk>/edit/", LoanUpdateView.as_view(), name="edit_loan"),
    path("loan/<int:pk>/close/", close_loan, name="close_loan"),
    path("loans/<int:loan_id>/note/add/", add_note, name="add_note"),
    path(
        "loans/<int:loan_id>/note/<int:note_id>/delete/",
        delete_note,
        name="delete_note",
    ),
    path(
        "loans/<int:loan_id>/documents/upload/", upload_document, name="upload_document"
    ),
    path(
        "loans/<int:loan_id>/documents/<int:document_id>/delete/",
        delete_document,
        name="delete_document",
    ),
    path("documents/", documents_dashboard, name="documents_dashboard"),
    path("documents/upload/", upload_document, name="document_upload"),
    path("documents/<int:document_id>/view/", view_document, name="view_document"),
    path(
        "documents/<int:document_id>/download/",
        download_document,
        name="download_document",
    ),
    path(
        "documents/<int:document_id>/delete/", delete_document, name="document_delete"
    ),
    path(
        "loans/<int:loan_id>/disbursements/",
        LoanDisbursementListView.as_view(),
        name="loan_disbursement_list",
    ),
    path(
        "disbursement/<int:pk>/",
        LoanDisbursementDetailView.as_view(),
        name="loan_disbursement_detail",
    ),
    path(
        "loans/<int:loan_id>/disbursement/create/",
        LoanDisbursementCreateView.as_view(),
        name="create_disbursement",
    ),
    path(
        "disbursement/<int:pk>/edit/",
        LoanDisbursementUpdateView.as_view(),
        name="edit_disbursement",
    ),
    path(
        "disbursement/<int:pk>/delete/",
        LoanDisbursementDeleteView.as_view(),
        name="delete_disbursement",
    ),
    path("notifications/", notifications_dashboard, name="notifications_dashboard"),
    path(
        "<int:notification_id>/read/",
        mark_notification_read,
        name="mark_notification_read",
    ),
    path(
        "mark-all-read/",
        mark_all_notifications_read,
        name="mark_all_notifications_read",
    ),
    path("support/", support_dashboard, name="support_dashboard"),
    path("support/create/", create_support_ticket, name="create_support_ticket"),
    path(
        "support/ticket/<int:ticket_id>/",
        support_ticket_detail,
        name="support_ticket_detail",
    ),
    path("settings/", settings_dashboard, name="settings_dashboard"),
    path(
        "settings/user/<int:user_id>/",
        settings_dashboard,
        name="settings_dashboard_user",
    ),
    path("settings/profile/update/", update_profile, name="update_profile"),
    path(
        "settings/user/<int:user_id>/profile/update/",
        update_profile,
        name="update_profile_user",
    ),
    path("settings/password/update/", update_password, name="update_password"),
    path(
        "settings/user/<int:user_id>/password/update/",
        update_password,
        name="update_password_user",
    ),
    path(
        "settings/notifications/update/",
        update_notification_preferences,
        name="update_notification_preferences",
    ),
    path(
        "settings/user/<int:user_id>/notifications/update/",
        update_notification_preferences,
        name="update_notification_preferences_user",
    ),
    path(
        "settings/appearance/update/",
        update_appearance_preferences,
        name="update_appearance_preferences",
    ),
    path(
        "settings/user/<int:user_id>/appearance/update/",
        update_appearance_preferences,
        name="update_appearance_preferences_user",
    ),
    path(
        "settings/privacy/update/",
        update_privacy_settings,
        name="update_privacy_settings",
    ),
    path(
        "settings/user/<int:user_id>/privacy/update/",
        update_privacy_settings,
        name="update_privacy_settings_user",
    ),
    path("settings/theme/update/", update_settings_theme, name="update_settings_theme"),
    path(
        "settings/user/<int:user_id>/theme/update/",
        update_settings_theme,
        name="update_settings_theme_user",
    ),
    path("settings/logout-all-devices/", logout_all_devices, name="logout_all_devices"),
    path(
        "settings/user/<int:user_id>/logout-all-devices/",
        logout_all_devices,
        name="logout_all_devices_user",
    ),
    path("settings/banks/add/", add_bank_account, name="add_bank_account"),
    path(
        "settings/user/<int:user_id>/banks/add/",
        add_bank_account,
        name="add_bank_account_user",
    ),
    path(
        "settings/banks/<int:pk>/delete/",
        delete_bank_account,
        name="delete_bank_account",
    ),
    path(
        "settings/user/<int:user_id>/banks/<int:pk>/delete/",
        delete_bank_account,
        name="delete_bank_account_user",
    ),
    path(
        "settings/banks/<int:pk>/default/",
        set_default_bank_account,
        name="set_default_bank_account",
    ),
    path(
        "settings/user/<int:user_id>/banks/<int:pk>/default/",
        set_default_bank_account,
        name="set_default_bank_account_user",
    ),
    # ────────────────────────────────────────────────────────────────
    path("settings/banks/", admin_banks, name="admin_banks"),
    path("banks/", admin_banks, name="admin_banks"),
    path(
        "activity-logs/",
        activity_logs_dashboard,
        name="activity_logs_dashboard",
    ),
    path("reports/", admin_reports, name="admin_reports"),
    path("reports/advanced/", advanced_reports, name="advanced_reports"),
    path(
        "reports/advanced/<str:report_key>/<str:format>/",
        export_advanced_report,
        name="export_advanced_report",
    ),
    path("loans/<int:loan_id>/restructure/", loan_restructure, name="loan_restructure"),
    path(
        "restructure/<int:request_id>/review/",
        review_loan_restructure,
        name="review_loan_restructure",
    ),
    path(
        "restructure/<int:request_id>/sanction-letter/",
        restructuring_sanction_letter,
        name="restructuring_sanction_letter",
    ),
    path("loans/<int:loan_id>/writeoff/", create_writeoff, name="create_writeoff"),
    path("writeoff/<int:writeoff_id>/review/", review_writeoff, name="review_writeoff"),
    path("loans/<int:loan_id>/topup/", topup_request, name="topup_request"),
    path("loans/<int:loan_id>/refinance/", refinance_request, name="refinance_request"),
    path(
        "topup/<int:request_id>/review/",
        review_topup_request,
        name="review_topup_request",
    ),
    path(
        "refinance/<int:request_id>/review/",
        review_refinance_request,
        name="review_refinance_request",
    ),
    path("legal-recovery/", legal_recovery, name="legal_recovery"),
    path(
        "loans/<int:loan_id>/legal-case/", create_legal_case, name="create_legal_case"
    ),
    path(
        "loans/<int:loan_id>/field-visit/",
        create_field_visit,
        name="create_field_visit",
    ),
    path(
        "loans/<int:loan_id>/repossession/",
        create_repossession,
        name="create_repossession",
    ),
    path("mobile/", mobile_dashboard, name="mobile_dashboard"),
    path(
        "mobile/push-subscription/",
        save_push_subscription,
        name="save_push_subscription",
    ),
    path(
        "mobile/offline-sync/", offline_collection_sync, name="offline_collection_sync"
    ),
    path(
        "reports/export/<str:report_type>/<str:format>/",
        export_admin_report,
        name="export_admin_report",
    ),
]
