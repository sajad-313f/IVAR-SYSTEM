"""Same-origin bridge for the private vendor issuer, embedded inside IVAR GAMING."""
from flask import Blueprint, Response, current_app, g, request

from .core import owner_or_dev

bp = Blueprint('vendor_console', __name__, url_prefix='/api/vendor-console')


@bp.route('/', defaults={'subpath': ''}, methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'])
@bp.route('/<path:subpath>', methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'])
@owner_or_dev
def proxy(subpath):
    # The issuer contains the signing key and all customer licenses. Never expose it to
    # employees, tenant previews, or non-owner accounts.
    if g.get('preview_tenant_id') is not None:
        return {'error': 'لوحة إصدار الأكواد غير متاحة أثناء معاينة نسخة الزبون'}, 403

    client_factory = current_app.config.get('IVAR_VENDOR_APP')
    if client_factory is None:
        return {'error': 'خدمة إصدار الأكواد غير مهيأة'}, 503

    headers = {}
    for name in ('Cookie', 'Content-Type', 'Accept', 'X-Vendor'):
        value = request.headers.get(name)
        if value:
            headers[name] = value
    client = client_factory(use_cookies=False)
    upstream = client.open(
        '/' + subpath,
        method=request.method,
        headers=headers,
        data=request.get_data(),
        query_string=request.query_string,
        content_type=request.content_type,
    )
    response = Response(upstream.get_data(), status=upstream.status_code)
    for name, value in upstream.headers:
        if name.lower() in ('content-type', 'content-disposition', 'cache-control', 'set-cookie',
                            'x-content-type-options', 'x-frame-options', 'referrer-policy',
                            'content-security-policy'):
            response.headers.add(name, value)
    return response
