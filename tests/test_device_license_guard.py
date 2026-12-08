import base64
import hashlib
import time
import uuid

import pytest
from flask import g

from ivar import core
from ivar.core import ApiError


def _b64(value):
    return base64.urlsafe_b64encode(value).decode().rstrip('=')


def test_active_tenant_requires_signed_device_proof(env, monkeypatch):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    public_text = _b64(public)
    tenant_id = 88771
    nonce = uuid.uuid4().hex
    timestamp = str(int(time.time() * 1000))
    message = (f'IVAR-API-REQUEST-v1\\nGET\\n/api/products\\n\\n{timestamp}\\n{nonce}\\n{hashlib.sha256(bytes()).hexdigest()}').encode()
    signature = _b64(key.sign(message))
    license_row = {'status': 'active', 'active_device_id': hashlib.sha256(public).hexdigest(),
                   'active_public_key': public_text}

    def fake_qone(sql, args=()):
        if 'platform_operators' in sql:
            return None
        if 'tenant_licenses' in sql:
            return license_row
        if 'tenant_license_request_nonces' in sql:
            return None
        raise AssertionError('Unexpected query: ' + sql)

    writes = []
    class InsertResult:
        rowcount = 1
    def fake_run(sql, args=()):
        writes.append((sql, args))
        return InsertResult()
    monkeypatch.setattr(core, 'qone', fake_qone)
    monkeypatch.setattr(core, 'run', fake_run)
    monkeypatch.setitem(env.config, 'TESTING', False)

    headers = {
        'X-IVAR-Device-Public-Key': public_text,
        'X-IVAR-Device-Signature': signature,
        'X-IVAR-Device-Timestamp': timestamp,
        'X-IVAR-Device-Nonce': nonce,
    }
    with env.test_request_context('/api/products', method='GET', headers=headers):
        g.user = {'id': 77, 'tenant_id': tenant_id}
        core._tenant_license_request_guard()
    assert any(sql.startswith('INSERT OR IGNORE INTO tenant_license_request_nonces') for sql, _ in writes)

    with env.test_request_context('/api/products', method='GET'):
        g.user = {'id': 77, 'tenant_id': tenant_id}
        with pytest.raises(ApiError) as error:
            core._tenant_license_request_guard()
        assert error.value.status == 403


def test_active_tenant_accepts_secure_enclave_es256_proof(env, monkeypatch):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    key = ec.generate_private_key(ec.SECP256R1())
    public = key.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    public_text = _b64(public)
    timestamp = str(int(time.time() * 1000))
    nonce = uuid.uuid4().hex
    message = (f'IVAR-API-REQUEST-v1\\nGET\\n/api/products\\n\\n{timestamp}\\n{nonce}\\n{hashlib.sha256(bytes()).hexdigest()}').encode()
    signature = _b64(key.sign(message, ec.ECDSA(hashes.SHA256())))
    license_row = {'status': 'active', 'active_algorithm': 'ES256',
                   'active_device_id': hashlib.sha256(public).hexdigest(),
                   'active_public_key': public_text}

    def fake_qone(sql, args=()):
        if 'platform_operators' in sql:
            return None
        if 'tenant_licenses' in sql:
            return license_row
        return None

    monkeypatch.setattr(core, 'qone', fake_qone)
    monkeypatch.setattr(core, 'run', lambda sql, args=(): type('Result', (), {'rowcount': 1})())
    monkeypatch.setitem(env.config, 'TESTING', False)
    headers = {
        'X-IVAR-Device-Algorithm': 'ES256',
        'X-IVAR-Device-Public-Key': public_text,
        'X-IVAR-Device-Signature': signature,
        'X-IVAR-Device-Timestamp': timestamp,
        'X-IVAR-Device-Nonce': nonce,
    }
    with env.test_request_context('/api/products', method='GET', headers=headers):
        g.user = {'id': 78, 'tenant_id': 88772}
        core._tenant_license_request_guard()


def test_unissued_tenant_is_not_locked_out_by_license_schema(env, monkeypatch):
    """Existing customers keep working until the platform operator explicitly issues a code."""
    def fake_qone(sql, args=()):
        if 'platform_operators' in sql:
            return None
        if 'tenant_licenses' in sql:
            return {'status': 'unissued'}
        raise AssertionError('Unexpected query: ' + sql)

    monkeypatch.setattr(core, 'qone', fake_qone)
    monkeypatch.setitem(env.config, 'TESTING', False)
    with env.test_request_context('/api/products', method='GET'):
        g.user = {'id': 79, 'tenant_id': 88773}
        assert core._tenant_license_request_guard() is None


def test_device_signature_binds_post_body_and_rejects_tampering(env, monkeypatch):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    public_text = _b64(public)
    original_body = b'{"name":"original"}'
    body_hash = hashlib.sha256(original_body).hexdigest()
    timestamp = str(int(time.time() * 1000))
    nonce = uuid.uuid4().hex
    message = (f'IVAR-API-REQUEST-v1\\\\nPOST\\\\n/api/products\\\\n\\\\n{timestamp}\\\\n{nonce}\\\\n{body_hash}').encode()
    signature = _b64(key.sign(message))
    license_row = {'status': 'active', 'active_device_id': hashlib.sha256(public).hexdigest(),
                   'active_public_key': public_text}

    def fake_qone(sql, args=()):
        if 'platform_operators' in sql:
            return None
        if 'tenant_licenses' in sql:
            return license_row
        if 'tenant_license_request_nonces' in sql:
            return None
        raise AssertionError('Unexpected query: ' + sql)

    class InsertResult:
        rowcount = 1

    monkeypatch.setattr(core, 'qone', fake_qone)
    monkeypatch.setattr(core, 'run', lambda sql, args=(): InsertResult())
    monkeypatch.setitem(env.config, 'TESTING', False)
    headers = {
        'X-IVAR-Device-Public-Key': public_text,
        'X-IVAR-Device-Signature': signature,
        'X-IVAR-Device-Timestamp': timestamp,
        'X-IVAR-Device-Nonce': nonce,
    }
    with env.test_request_context('/api/products', method='POST', data=original_body, headers=headers):
        g.user = {'id': 80, 'tenant_id': 88774}
        core._tenant_license_request_guard()
    with env.test_request_context('/api/products', method='POST', data=b'{"name":"tampered"}', headers=headers):
        g.user = {'id': 80, 'tenant_id': 88774}
        with pytest.raises(ApiError) as error:
            core._tenant_license_request_guard()
        assert error.value.status == 403
