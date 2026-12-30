from accounts.models import Company


class ActiveCompanyMiddleware:
    """Applies the selected company to staff requests without changing borrower ownership."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.user.active_company = None
        if request.user.is_authenticated and (
            request.user.is_staff or request.user.is_superuser
        ):
            company_id = request.session.get("active_company_id")
            if company_id:
                request.user.active_company = Company.objects.filter(
                    pk=company_id, active=True
                ).first()
                if request.user.active_company is None:
                    request.session.pop("active_company_id", None)
        return self.get_response(request)
