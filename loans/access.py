from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect

ROLE_PERMISSIONS = {
    "loan_officer": {"approval", "documents", "loans"},
    "credit_manager": {"approval", "documents", "loans", "reports"},
    "collection_officer": {"collections", "loans", "reports"},
    "finance_officer": {"payments", "settlements", "reports"},
    "support_agent": {"support", "documents"},
    "auditor": {"reports", "documents", "collections", "approval"},
}


def can_access(user, area):
    if not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    try:
        role = user.profile.role
        if user.is_staff and role == "guest":
            return True
        return area in ROLE_PERMISSIONS.get(role, set())
    except AttributeError:
        return user.is_staff


def staff_area(area):
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(request, *args, **kwargs):
            if not can_access(request.user, area):
                messages.error(
                    request, "You do not have permission to access this workspace."
                )
                return redirect("dashboard")
            return view(request, *args, **kwargs)

        return wrapped

    return decorator
