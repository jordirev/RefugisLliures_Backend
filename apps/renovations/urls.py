from django.urls import path

from . import views

urlpatterns = [
    path('', views.RenovationListAPIView.as_view(), name='renovation_list'),
    path('finished/', views.FinishedRenovationsAPIView.as_view(), name='renovation_finished'),
    path('<str:id>/', views.RenovationAPIView.as_view(), name='renovation_detail'),
    path('<str:id>/finish/', views.RenovationFinishAPIView.as_view(), name='renovation_finish'),
    path('<str:id>/participants/', views.RenovationParticipantsAPIView.as_view(), name='renovation_participants'),
    path('<str:id>/participants/<str:uid>/', views.RenovationParticipantDetailAPIView.as_view(),
         name='renovation_participant_detail'),
]

refuge_urlpatterns = [
    path('<str:id>/renovations/', views.RefugeRenovationsAPIView.as_view(), name='refuge_renovations'),
]
