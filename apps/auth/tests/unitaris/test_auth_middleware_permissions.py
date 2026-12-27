import pytest
from unittest.mock import Mock, MagicMock, patch
from django.http import JsonResponse
from django.test import RequestFactory
from rest_framework import status
from rest_framework.test import APIRequestFactory
from rest_framework import exceptions
from firebase_admin import auth

from apps.auth.middleware import FirebaseAuthenticationMiddleware
from apps.auth.authentication import FirebaseAuthentication
from apps.auth.permissions import (
    is_firebase_admin, IsSameUser, IsFirebaseAdmin,
)


@pytest.fixture
def request_factory():
    return RequestFactory()


@pytest.fixture
def api_request_factory():
    return APIRequestFactory()


@pytest.fixture
def valid_token():
    return "valid_firebase_token_12345"


@pytest.fixture
def expired_token():
    return "expired_firebase_token_12345"


@pytest.fixture
def invalid_token():
    return "invalid_firebase_token_12345"


@pytest.fixture
def decoded_token():
    return {
        'uid': 'test_uid_12345',
        'email_verified': True,
        'name': 'Test User'
    }


@pytest.fixture
def mock_firebase_user():
    user = Mock()
    user.uid = 'test_uid_12345'
    user.is_authenticated = True
    user.is_anonymous = False
    return user


@pytest.fixture
def mock_object_with_uid():
    obj = Mock()
    obj.uid = 'test_uid_12345'
    return obj


@pytest.fixture
def mock_object_with_creator_uid():
    obj = Mock()
    obj.creator_uid = 'test_uid_12345'
    return obj


@pytest.fixture
def mock_view():
    view = Mock()
    view.kwargs = {}
    return view


class TestFirebaseAuthenticationMiddleware:
    def test_excluded_path_health(self, request_factory):
        middleware = FirebaseAuthenticationMiddleware(get_response=lambda r: None)
        request = request_factory.get('/api/health/')
        
        result = middleware.process_request(request)
        assert result is None
    
    def test_excluded_path_refugis(self, request_factory):
        middleware = FirebaseAuthenticationMiddleware(get_response=lambda r: None)
        request = request_factory.get('/api/refuges/')
        
        result = middleware.process_request(request)
        assert result is None
    
    def test_excluded_path_admin(self, request_factory):
        middleware = FirebaseAuthenticationMiddleware(get_response=lambda r: None)
        request = request_factory.get('/admin/')
        
        result = middleware.process_request(request)
        assert isinstance(result, JsonResponse)
        assert result.status_code == status.HTTP_401_UNAUTHORIZED
    
    def test_no_authorization_header(self, request_factory):
        middleware = FirebaseAuthenticationMiddleware(get_response=lambda r: None)
        request = request_factory.get('/api/users/')
        
        result = middleware.process_request(request)
        
        assert isinstance(result, JsonResponse)
        assert result.status_code == status.HTTP_401_UNAUTHORIZED
        
        import json
        content = json.loads(result.content)
        assert 'error' in content
        assert content['error'] == 'No autenticat'
    
    def test_invalid_authorization_format_no_bearer(self, request_factory):
        middleware = FirebaseAuthenticationMiddleware(get_response=lambda r: None)
        request = request_factory.get('/api/users/')
        request.META['HTTP_AUTHORIZATION'] = 'InvalidFormat token123'
        
        result = middleware.process_request(request)
        
        assert isinstance(result, JsonResponse)
        assert result.status_code == status.HTTP_401_UNAUTHORIZED
    
    def test_invalid_authorization_format_only_bearer(self, request_factory):
        middleware = FirebaseAuthenticationMiddleware(get_response=lambda r: None)
        request = request_factory.get('/api/users/')
        request.META['HTTP_AUTHORIZATION'] = 'Bearer'
        
        result = middleware.process_request(request)
        
        assert isinstance(result, JsonResponse)
        assert result.status_code == status.HTTP_401_UNAUTHORIZED
    
    @patch('apps.auth.middleware.auth.verify_id_token')
    def test_valid_token(self, mock_verify, request_factory, valid_token, decoded_token):
        mock_verify.return_value = decoded_token
        
        middleware = FirebaseAuthenticationMiddleware(get_response=lambda r: None)
        request = request_factory.get('/api/users/')
        request.META['HTTP_AUTHORIZATION'] = f'Bearer {valid_token}'
        
        result = middleware.process_request(request)
        
        assert result is None
        assert hasattr(request, 'firebase_user')
        assert hasattr(request, 'user_uid')
        assert request.firebase_user == decoded_token
        assert request.user_uid == 'test_uid_12345'
        mock_verify.assert_called_once_with(valid_token)
    
    @patch('apps.auth.middleware.auth.verify_id_token')
    def test_expired_token(self, mock_verify, request_factory, expired_token):
        mock_verify.side_effect = auth.ExpiredIdTokenError('Token expired', Exception('cause'))
        
        middleware = FirebaseAuthenticationMiddleware(get_response=lambda r: None)
        request = request_factory.get('/api/users/')
        request.META['HTTP_AUTHORIZATION'] = f'Bearer {expired_token}'
        
        result = middleware.process_request(request)
        
        assert isinstance(result, JsonResponse)
        assert result.status_code == status.HTTP_401_UNAUTHORIZED
        
        import json
        content = json.loads(result.content)
        assert content['message'] == 'Token expirat'
    
    @patch('apps.auth.middleware.auth.verify_id_token')
    def test_revoked_token(self, mock_verify, request_factory, valid_token):
        mock_verify.side_effect = auth.RevokedIdTokenError('Token revoked')
        
        middleware = FirebaseAuthenticationMiddleware(get_response=lambda r: None)
        request = request_factory.get('/api/users/')
        request.META['HTTP_AUTHORIZATION'] = f'Bearer {valid_token}'
        
        result = middleware.process_request(request)
        
        assert isinstance(result, JsonResponse)
        assert result.status_code == status.HTTP_401_UNAUTHORIZED
        
        import json
        content = json.loads(result.content)
        assert content['message'] == 'Token revocat'
    
    @patch('apps.auth.middleware.auth.verify_id_token')
    def test_invalid_token(self, mock_verify, request_factory, invalid_token):
        mock_verify.side_effect = auth.InvalidIdTokenError('Invalid token')
        
        middleware = FirebaseAuthenticationMiddleware(get_response=lambda r: None)
        request = request_factory.get('/api/users/')
        request.META['HTTP_AUTHORIZATION'] = f'Bearer {invalid_token}'
        
        result = middleware.process_request(request)
        
        assert isinstance(result, JsonResponse)
        assert result.status_code == status.HTTP_401_UNAUTHORIZED
        
        import json
        content = json.loads(result.content)
        assert content['message'] == 'Token invàlid'
    
    @patch('apps.auth.middleware.auth.verify_id_token')
    def test_generic_exception(self, mock_verify, request_factory, valid_token):
        mock_verify.side_effect = Exception('Generic error')
        
        middleware = FirebaseAuthenticationMiddleware(get_response=lambda r: None)
        request = request_factory.get('/api/users/')
        request.META['HTTP_AUTHORIZATION'] = f'Bearer {valid_token}'
        
        result = middleware.process_request(request)
        
        assert isinstance(result, JsonResponse)
        assert result.status_code == status.HTTP_401_UNAUTHORIZED
        
        import json
        content = json.loads(result.content)
        assert 'Error verificant el token' in content['message']


class TestFirebaseAuthentication:
    def test_authenticate_with_middleware_data(self, api_request_factory, decoded_token):
        auth_backend = FirebaseAuthentication()
        request = api_request_factory.get('/api/users/')
        request.firebase_user = decoded_token
        request.user_uid = 'test_uid_12345'
        
        result = auth_backend.authenticate(request)
        
        assert result is not None
        user, token = result
        assert user.uid == 'test_uid_12345'
        assert user.is_authenticated is True
        assert user.is_anonymous is False
        assert token == decoded_token
    
    def test_authenticate_without_header(self, api_request_factory):
        auth_backend = FirebaseAuthentication()
        request = api_request_factory.get('/api/users/')
        
        result = auth_backend.authenticate(request)
        
        assert result is None
    
    def test_authenticate_invalid_format_no_bearer(self, api_request_factory):
        auth_backend = FirebaseAuthentication()
        request = api_request_factory.get('/api/users/')
        request.META['HTTP_AUTHORIZATION'] = 'InvalidFormat token123'
        
        with pytest.raises(exceptions.AuthenticationFailed) as exc_info:
            auth_backend.authenticate(request)
        
        assert 'Format del token invàlid' in str(exc_info.value)
    
    def test_authenticate_invalid_format_only_bearer(self, api_request_factory):
        auth_backend = FirebaseAuthentication()
        request = api_request_factory.get('/api/users/')
        request.META['HTTP_AUTHORIZATION'] = 'Bearer'
        
        with pytest.raises(exceptions.AuthenticationFailed) as exc_info:
            auth_backend.authenticate(request)
        
        assert 'Format del token invàlid' in str(exc_info.value)
    
    def test_authenticate_token_no_verificat_pel_middleware(self, api_request_factory, valid_token):
        request = api_request_factory.get('/api/users/')
        request.META['HTTP_AUTHORIZATION'] = f'Bearer {valid_token}'
        
        with pytest.raises(exceptions.AuthenticationFailed) as exc_info:
            FirebaseAuthentication().authenticate(request)
        
        assert 'Format del token invàlid' in str(exc_info.value)
    
    def test_authenticate_header(self, api_request_factory):
        auth_backend = FirebaseAuthentication()
        request = api_request_factory.get('/api/users/')
        
        result = auth_backend.authenticate_header(request)
        
        assert result == 'Bearer realm="api"'


class TestIsSameUser:
    def test_has_permission_unauthenticated_user(self, api_request_factory, mock_view):
        permission = IsSameUser()
        request = api_request_factory.get('/api/users/')
        request.user = None
        
        result = permission.has_permission(request, mock_view)
        
        assert result is False
    
    def test_has_permission_user_without_is_authenticated(self, api_request_factory, mock_view):
        permission = IsSameUser()
        request = api_request_factory.get('/api/users/')
        request.user = Mock()
        del request.user.is_authenticated
        
        result = permission.has_permission(request, mock_view)
        
        assert result is False
    
    def test_has_permission_same_user_with_uid_in_url(self, api_request_factory, mock_firebase_user, mock_view):
        permission = IsSameUser()
        request = api_request_factory.get('/api/users/test_uid_12345/')
        request.user = mock_firebase_user
        mock_view.kwargs = {'uid': 'test_uid_12345'}
        
        result = permission.has_permission(request, mock_view)
        
        assert result is True
    
    def test_has_permission_different_user_with_uid_in_url(self, api_request_factory, mock_firebase_user, mock_view):
        permission = IsSameUser()
        request = api_request_factory.get('/api/users/another_uid/')
        request.user = mock_firebase_user
        mock_view.kwargs = {'uid': 'another_uid'}
        
        result = permission.has_permission(request, mock_view)
        
        assert result is False
    
    def test_has_permission_no_uid_in_url(self, api_request_factory, mock_firebase_user, mock_view):
        permission = IsSameUser()
        request = api_request_factory.get('/api/users/')
        request.user = mock_firebase_user
        mock_view.kwargs = {}
        
        result = permission.has_permission(request, mock_view)
        
        assert result is False


class TestPermissionsExtended:
    def test_is_firebase_admin_helper(self):
        request = MagicMock()
        request.user_claims = {'role': 'admin'}
        assert is_firebase_admin(request) is True

        request.user_claims = {'role': 'user'}
        assert is_firebase_admin(request) is False

        request = MagicMock()
        request.user_claims = {}
        request.user.claims = {'role': 'admin'}
        assert is_firebase_admin(request) is True

        request.user.claims = {}
        assert is_firebase_admin(request) is False

    def test_is_firebase_admin_permission(self):
        perm = IsFirebaseAdmin()
        request = MagicMock()
        view = MagicMock()
        
        request.user.is_authenticated = True
        with patch('apps.auth.permissions.is_firebase_admin', return_value=True):
            assert perm.has_permission(request, view) is True
            
        with patch('apps.auth.permissions.is_firebase_admin', return_value=False):
            assert perm.has_permission(request, view) is False
            
        request.user.is_authenticated = False
        assert perm.has_permission(request, view) is False


class TestAuthenticationIntegration:
    @patch('apps.auth.middleware.auth.verify_id_token')
    def test_full_authentication_flow(self, mock_verify, request_factory, valid_token, decoded_token):
        mock_verify.return_value = decoded_token
        
        middleware = FirebaseAuthenticationMiddleware(get_response=lambda r: None)
        request = request_factory.get('/api/users/test_uid_12345/')
        request.META['HTTP_AUTHORIZATION'] = f'Bearer {valid_token}'
        
        middleware_result = middleware.process_request(request)
        assert middleware_result is None
        assert hasattr(request, 'firebase_user')
        assert hasattr(request, 'user_uid')
        
        auth_backend = FirebaseAuthentication()
        auth_result = auth_backend.authenticate(request)
        assert auth_result is not None
        user, token = auth_result
        
        permission = IsSameUser()
        mock_view = Mock()
        mock_view.kwargs = {'uid': 'test_uid_12345'}
        
        request.user = user
        
        permission_result = permission.has_permission(request, mock_view)
        assert permission_result is True
    
    @patch('apps.auth.middleware.auth.verify_id_token')
    def test_authentication_fails_for_different_user(self, mock_verify, request_factory, valid_token, decoded_token):
        mock_verify.return_value = decoded_token
        
        middleware = FirebaseAuthenticationMiddleware(get_response=lambda r: None)
        request = request_factory.get('/api/users/another_uid/')
        request.META['HTTP_AUTHORIZATION'] = f'Bearer {valid_token}'
        
        middleware_result = middleware.process_request(request)
        assert middleware_result is None
        
        auth_backend = FirebaseAuthentication()
        auth_result = auth_backend.authenticate(request)
        user, token = auth_result
        
        permission = IsSameUser()
        mock_view = Mock()
        mock_view.kwargs = {'uid': 'another_uid'}
        request.user = user
        
        permission_result = permission.has_permission(request, mock_view)
        assert permission_result is False
    
    def test_middleware_blocks_unauthenticated_request(self, request_factory):
        middleware = FirebaseAuthenticationMiddleware(get_response=lambda r: None)
        request = request_factory.get('/api/users/test_uid/')
        
        result = middleware.process_request(request)
        
        assert isinstance(result, JsonResponse)
        assert result.status_code == status.HTTP_401_UNAUTHORIZED
