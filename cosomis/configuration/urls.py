from django.urls import path

from configuration import views

app_name = 'configuration'
urlpatterns = [
    path('', views.home, name='home'),
    path('<slug:slug>/', views.list_view, name='list'),
    path('<slug:slug>/create/', views.create, name='create'),
    path('<slug:slug>/<int:pk>/', views.update, name='update'),
    path('<slug:slug>/<int:pk>/delete/', views.delete, name='delete'),
    path('<slug:slug>/<int:pk>/history/', views.history, name='history'),
]
