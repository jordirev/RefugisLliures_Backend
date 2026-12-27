from django.urls import path

from . import views

urlpatterns = [
    path('users/<str:uid>/push-devices/', views.PushDevicesAPIView.as_view(), name='user_push_devices'),
    path('users/<str:uid>/notification-settings/', views.NotificationSettingsAPIView.as_view(),
         name='user_notification_settings'),
]
