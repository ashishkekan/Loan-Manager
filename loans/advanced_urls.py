from django.urls import path

from loans.advanced_views import (
    approval_history,
    approval_transition,
    approvals_dashboard,
    collection_activity,
    collections_dashboard,
    investor_dashboard,
    kyc_dashboard,
    kyc_review,
    kyc_upload,
    operations_dashboard,
    settlement_quote,
    review_settlement,
    submit_loan_for_approval,
)

urlpatterns = [
    path("collections/", collections_dashboard, name="collections_dashboard"),
    path(
        "collections/<int:case_id>/activity/",
        collection_activity,
        name="collection_activity",
    ),
    path("approvals/", approvals_dashboard, name="approvals_dashboard"),
    path(
        "loans/<int:loan_id>/submit/",
        submit_loan_for_approval,
        name="submit_loan_for_approval",
    ),
    path(
        "approvals/<int:approval_id>/transition/",
        approval_transition,
        name="approval_transition",
    ),
    path(
        "approvals/<int:approval_id>/history/",
        approval_history,
        name="approval_history",
    ),
    path("kyc/", kyc_dashboard, name="kyc_dashboard"),
    path("kyc/upload/", kyc_upload, name="kyc_upload"),
    path("kyc/<int:document_id>/review/", kyc_review, name="kyc_review"),
    path("metrics/", operations_dashboard, name="operations_dashboard"),
    path("loans/<int:loan_id>/settlement/", settlement_quote, name="settlement_quote"),
    path(
        "settlements/<int:quote_id>/review/",
        review_settlement,
        name="review_settlement",
    ),
    path("investors/", investor_dashboard, name="investor_dashboard"),
]
