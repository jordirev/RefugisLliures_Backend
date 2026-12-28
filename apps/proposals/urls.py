from django.urls import path

from . import views

urlpatterns = [
    path('refuges-proposals/', views.ProposalCollectionAPIView.as_view(),
         name='refuge_proposal_collection'),
    path('my-refuges-proposals/', views.MyProposalCollectionAPIView.as_view(),
         name='my_refuge_proposal_collection'),
    path('refuges-proposals/<str:proposal_id>/confirm/', views.ProposalConfirmAPIView.as_view(),
         name='refuge_proposal_confirm'),
    path('refuges-proposals/<str:proposal_id>/', views.ProposalDetailAPIView.as_view(),
         name='refuge_proposal_detail'),
    path('refuges-proposals/<str:proposal_id>/cancel/', views.ProposalCancelAPIView.as_view(),
         name='refuge_proposal_cancel'),
    path('refuges-proposals/<str:proposal_id>/approve/', views.ProposalApproveAPIView.as_view(),
         name='refuge_proposal_approve'),
    path('refuges-proposals/<str:proposal_id>/reject/', views.ProposalRejectAPIView.as_view(),
         name='refuge_proposal_reject'),
]
