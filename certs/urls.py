from django.urls import path
from . import views

urlpatterns = [
    # Public endpoints
    path('', views.home_view, name='home'),
    path('verify/', views.verify_form_view, name='verify_form'),
    path('verify/<str:code>/', views.verify_detail_view, name='verify_detail'),

    # Organization management
    path('orgs/', views.org_list_view, name='org_list'),
    path('orgs/new/', views.org_create_view, name='org_create'),
    path('orgs/<int:org_id>/', views.org_detail_view, name='org_detail'),
    path('orgs/<int:org_id>/delete/', views.org_delete_view, name='org_delete'),
    path('orgs/<int:org_id>/members/add/', views.member_add_view, name='member_add'),
    path('orgs/<int:org_id>/members/<int:membership_id>/remove/', views.member_remove_view, name='member_remove'),

    # Event management
    path('orgs/<int:org_id>/events/new/', views.event_create_view, name='event_create'),
    path('events/<int:event_id>/', views.event_detail_view, name='event_detail'),
    path('events/<int:event_id>/edit/', views.event_edit_view, name='event_edit'),
    path('events/<int:event_id>/duplicate/', views.event_duplicate_view, name='event_duplicate'),
    path('events/<int:event_id>/delete/', views.event_delete_view, name='event_delete'),

    # Certificate issuing
    path('events/<int:event_id>/issue/', views.manual_issue_view, name='manual_issue'),
    path('events/<int:event_id>/upload/', views.csv_upload_view, name='event_upload'),
    path('events/<int:event_id>/upload/preview/', views.csv_preview_view, name='event_upload_preview'),
    path('events/<int:event_id>/upload/confirm/', views.csv_confirm_view, name='event_upload_confirm'),

    # Downloads & Revocation
    path('events/<int:event_id>/zip/', views.event_zip_view, name='event_zip'),
    path('certificates/<str:code>/pdf/', views.certificate_pdf_view, name='certificate_pdf'),
    path('certificates/<str:code>/revoke/', views.certificate_revoke_view, name='certificate_revoke'),
]
