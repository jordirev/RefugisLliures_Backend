from django.urls import path

from .views import UploadIntentsAPIView, UploadIntentsConfirmAPIView

urlpatterns = [
    path('media/upload-intents/', UploadIntentsAPIView.as_view(), name='media_upload_intents'),
    path('media/upload-intents/confirm/', UploadIntentsConfirmAPIView.as_view(), name='media_upload_intents_confirm'),
]
