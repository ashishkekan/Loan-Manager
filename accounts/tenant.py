OPERATIONS_ROLES = {
    "credit_manager",
    "loan_officer",
    "collection_officer",
    "finance_officer",
    "auditor",
}


def company_for(user):
    return getattr(user, "active_company", None) or getattr(
        getattr(user, "profile", None), "company", None
    )


def scope_loans(queryset, user):
    company = company_for(user)
    if user.is_staff and company is None:
        return queryset
    if company is not None and (
        user.is_staff
        or getattr(getattr(user, "profile", None), "role", "") in OPERATIONS_ROLES
    ):
        return queryset.filter(user__profile__company_id=company.pk)
    return queryset.filter(user=user)
