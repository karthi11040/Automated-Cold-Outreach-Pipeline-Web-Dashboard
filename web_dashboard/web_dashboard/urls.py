from django.urls import path
from web_dashboard import views

urlpatterns = [
    path('', views.landing_page, name='landing_page'),
    path('pipeline/run/', views.run_pipeline, name='run_pipeline'),
    path('pipeline/status/<str:task_id>/', views.pipeline_status, name='pipeline_status'),
    path('pipeline/confirm/<str:task_id>/', views.confirm_send, name='confirm_send'),
    path('pipeline/clear-cache/', views.clear_cache, name='clear_cache'),
    path('pipeline/download/<str:task_id>/', views.download_json, name='download_json'),
    path('pipeline/progress/<str:task_id>/', views.view_progress, name='view_progress'),
]
