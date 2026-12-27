from django.urls import path

from . import views

urlpatterns = [
    path('', views.ExperienceListAPIView.as_view(), name='experience_list'),
    path('<str:experience_id>/', views.ExperienceDetailAPIView.as_view(), name='experience_detail'),
]
