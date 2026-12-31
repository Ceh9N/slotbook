from django.urls import path
from drf_spectacular.views import SpectacularAPIView

from . import views

urlpatterns = [
    path('me', views.Me.as_view(), name='me'),
    path('sites', views.SiteList.as_view(), name='sites'),
    path('sites/<str:code>/slots', views.SiteSlots.as_view(), name='site-slots'),
    path('bookings', views.BookingList.as_view(), name='bookings'),
    path('bookings/<int:pk>', views.BookingDetail.as_view(), name='booking'),
    path('bookings/<int:pk>/cancel', views.CancelBooking.as_view(), name='cancel-booking'),
    path('schema', SpectacularAPIView.as_view(), name='schema'),
]
