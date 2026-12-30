from django.urls import path

from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('signin', views.signin, name='signin'),
    path('signout', views.signout, name='signout'),
    path('sites', views.sites, name='sites'),
    path('sites/<str:code>', views.board, name='board'),
    path('sites/<str:code>/<str:day>', views.board, name='board-day'),
    path('slots/<int:pk>/book', views.book, name='book'),
    path('bookings', views.bookings, name='bookings'),
    path('bookings/<int:pk>', views.booking, name='booking'),
    path('bookings/<int:pk>/cancel', views.cancel, name='cancel'),
]
