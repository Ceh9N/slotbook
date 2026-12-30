from django.contrib.auth import get_user_model
from rest_framework.authtoken.models import Token


class AccessKeyBackend:
    """Signs a user in with their API token, so one key works for the API and the screens.

    Users have no passwords; a key is made with `manage.py api_user`.
    """

    def authenticate(self, request, access_key=None, **kwargs):
        if not access_key:
            return None
        token = Token.objects.select_related('user').filter(key=access_key.strip()).first()
        if token is None or not token.user.is_active:
            return None
        return token.user

    def get_user(self, user_id):
        return get_user_model().objects.filter(pk=user_id, is_active=True).first()
