from django.urls import path

from . import views

urlpatterns = [
    path('', views.UsersCollectionAPIView.as_view(), name='users_collection'),
    path('<str:uid>/', views.UserDetailAPIView.as_view(), name='user_detail'),
    path('<str:uid>/avatar/', views.UserAvatarAPIView.as_view(), name='user_avatar'),
    path('<str:uid>/age-confirmation/', views.UserAgeConfirmationAPIView.as_view(),
         name='user_age_confirmation'),
    path('<str:uid>/data-export/', views.UserDataExportAPIView.as_view(), name='user_data_export'),
    path('<str:uid>/favorite-refuges/', views.UserFavouriteRefugesAPIView.as_view(),
         name='user_refugis_preferits'),
    path('<str:uid>/favorite-refuges/<str:refuge_id>/', views.UserFavouriteRefugesDetailAPIView.as_view(),
         name='user_favourite_refuges_delete'),
    path('<str:uid>/visited-refuges/', views.UserVisitedRefugesAPIView.as_view(), name='user_visited_refuges'),
    path('<str:uid>/visited-refuges/<str:refuge_id>/', views.UserVisitedRefugesDetailAPIView.as_view(),
         name='user_visited_refuges_delete'),
]
