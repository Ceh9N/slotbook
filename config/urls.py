from django.urls import include, path

urlpatterns = [
    path('api/', include('booking.api.urls')),
    path('', include('booking.urls')),
    path('', include('booking.web.urls')),
]
