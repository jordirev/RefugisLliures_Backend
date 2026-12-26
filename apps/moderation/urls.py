from django.urls import path

from . import views

urlpatterns = [
    path('media/reports/', views.MediaReportsAPIView.as_view(), name='media_reports'),
    path('admin/media-reports/', views.AdminMediaReportsAPIView.as_view(), name='admin_media_reports'),
    path('admin/media-reports/<str:id>/', views.AdminMediaReportDetailAPIView.as_view(),
         name='admin_media_report_detail'),
    path('text-reports/', views.TextReportsAPIView.as_view(), name='text_reports'),
    path('admin/text-reports/', views.AdminTextReportsAPIView.as_view(), name='admin_text_reports'),
    path('admin/text-reports/<str:id>/', views.AdminTextReportDetailAPIView.as_view(),
         name='admin_text_report_detail'),
    path('users/<str:uid>/moderation-notices/', views.UserModerationNoticesAPIView.as_view(),
         name='user_moderation_notices'),
]
