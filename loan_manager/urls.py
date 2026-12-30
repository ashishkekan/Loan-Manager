"""
URL configuration for loan_manager project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from django.views.generic import TemplateView

from accounts.views import custom_logout
from loans.views import protected_media

urlpatterns = [
    path(
        "manifest.webmanifest",
        TemplateView.as_view(
            template_name="manifest.webmanifest",
            content_type="application/manifest+json",
        ),
        name="pwa_manifest",
    ),
    path(
        "sw.js",
        TemplateView.as_view(
            template_name="sw.js", content_type="application/javascript"
        ),
        name="service_worker",
    ),
    path("media/<path:path>", protected_media, name="protected_media"),
    path("admin/", admin.site.urls),
    path("", TemplateView.as_view(template_name="index.html"), name="home"),
    path("accounts/logout/", custom_logout, name="logout"),
    path("", include("accounts.urls")),
    path("", include("loans.urls")),
    path("", include("payments.urls")),
    path("", include("dashboard.urls")),
    path("", include("marketplace.urls")),
    path("operations/", include("loans.advanced_urls")),
    path("portal/", include("loans.portal_urls")),
]
