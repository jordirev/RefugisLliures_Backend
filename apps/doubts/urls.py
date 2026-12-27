from django.urls import path

from . import views

urlpatterns = [
    path('', views.DoubtListAPIView.as_view(), name='doubt_list'),
    path('<str:doubt_id>/', views.DoubtDetailAPIView.as_view(), name='doubt_detail'),
    path('<str:doubt_id>/answers/', views.AnswerListAPIView.as_view(), name='answer_list'),
    path('<str:doubt_id>/answers/<str:answer_id>/', views.AnswerReplyAPIView.as_view(),
         name='answer_reply'),
]
