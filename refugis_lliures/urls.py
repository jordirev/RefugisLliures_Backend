from django.contrib import admin
from django.urls import path, include, re_path

from apps.core.swagger.views import SchemaView
from apps.renovations.urls import refuge_urlpatterns as refuge_renovations_urlpatterns

api_urlpatterns = [
    path('', include('apps.health.urls')),
    path('refuges/', include('apps.refuges.urls')),
    path('refuges/', include(refuge_renovations_urlpatterns)),
    path('', include('apps.visits.urls')),
    path('', include('apps.uploads.urls')),
    path('', include('apps.moderation.urls')),
    path('experiences/', include('apps.experiences.urls')),
    path('doubts/', include('apps.doubts.urls')),
    path('', include('apps.notifications.urls')),                               # /users/{uid}/push-devices/, /users/{uid}/notification-settings/
    path('users/', include('apps.accounts.urls')),
    path('renovations/', include('apps.renovations.urls')),
    path('', include('apps.proposals.urls')),
]

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/', include(api_urlpatterns)),
    
    re_path(r'^swagger(?P<format>\.json|\.yaml)$', SchemaView.without_ui(cache_timeout=0), name='schema-json'),
    path('swagger/', SchemaView.with_ui('swagger', cache_timeout=0), name='schema-swagger-ui'),
    path('redoc/', SchemaView.with_ui('redoc', cache_timeout=0), name='schema-redoc'),
]
