from django.urls import path
from . import views

urlpatterns = [
    path('token/', views.api_token_view, name='api_token'),
    path('events/<int:event_id>/certificates/', views.event_certificates_api_view, name='api_event_certificates'),
    path('certificates/<str:code>/revoke/', views.revoke_certificate_api_view, name='api_certificate_revoke'),
    path('verify/<str:code>/', views.verify_certificate_api_view, name='api_verify'),
]
