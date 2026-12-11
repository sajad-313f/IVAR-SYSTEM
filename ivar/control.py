"""«لوحة التحكم»: the developer's own control panel.

Mail center: the Gmail that sends customer invitations, the welcome email an owner gets after creating a password, announcements to
customers, private messages, and the developer's own notifications. Only platform operators can use it, and every path lives under
/api/platform/, which the licence gate refuses on a sold copy, so a customer's copy never has this section.

The Gmail address and its "app password" are typed by the developer into the panel and kept in instance/mail_config.json
(mode 600, git-ignored, not part of the database backups). The password is never returned by any endpoint, never written to a log
or to the audit trail."""
import re
from functools import wraps

from flask import Blueprint, g, jsonify

from .core import (DEFAULT_COMPANY, MAIL_HELP, ApiError, audit, body, company_name, email_page, mail_cfg, mail_prefs, now, public_base_url,
                   qall, qone, rate_limit, run, save_mail_prefs, send_email_ex, system_name, valid_email)
from .system import platform_only

bp = Blueprint('control', __name__, url_prefix='/api')


def control_only(fn):
    """Platform operators only, and never on a sold copy (a copy that holds the vendor's key): the customer's copy has no control panel."""
    @platform_only
    @wraps(fn)
    def wrapper(*a, **k):
        from . import license
        if license.sold_copy():
            raise ApiError('هذه الصفحة غير متاحة في هذه النسخة', 403)
        return fn(*a, **k)
    return wrapper

DEFAULT_WELCOME = ('يسعدنا انضمامك إلينا. نتمنى أن تكون تجربتك معنا مميزة، ونعدك بتقديم أفضل الخدمات والتحديثات باستمرار.\n'
                   'نحن هنا لمساعدتك في أي وقت.')
MAX_RECIPIENTS = 200


def _fill(text, **vals):
    """{name} {lounge} {system} placeholders; plain replace (never str.format), the result is escaped later by email_page."""
    for k, v in vals.items():
        text = text.replace('{' + k + '}', str(v))
    return text


def _operator_tid():
    return g.user['tenant_id'] if g.get('user') else None


def _customers(only_ids=None):
    """Active customer halls (not the developer's own) with their first active owner who has an email."""
    rows = qall("SELECT t.id,t.name,t.slug,t.status,"
                "(SELECT full_name FROM users WHERE tenant_id=t.id AND role='owner' AND status='active' ORDER BY id LIMIT 1) owner_name,"
                "(SELECT email FROM users WHERE tenant_id=t.id AND role='owner' AND status='active' ORDER BY id LIMIT 1) owner_email "
                "FROM tenants t WHERE t.id<>? ORDER BY t.id", (_operator_tid(),))
    rows = [r for r in rows if r['owner_email']]
    if only_ids is not None:
        rows = [r for r in rows if r['id'] in only_ids]
    return rows


# ---------------------------------------------------------------- the welcome email (called from the password-reset step)
def welcome_parts(name, lounge, slug=None):
    prefs = mail_prefs()
    text = (prefs.get('welcome_text') or DEFAULT_WELCOME).strip()
    vals = {'name': name, 'lounge': lounge, 'system': system_name()}
    base = public_base_url()
    url = (base + ('/c/' + slug + '/' if slug else '/')) if base else None      # the customer's own login address
    return ([f'أهلاً {name}،', f'أهلاً وسهلاً بك في عائلة {system_name()} ❤️', _fill(text, **vals),
             'تم إنشاء حسابك بنجاح. ادخل بالبريد الإلكتروني وكلمة المرور التي أنشأتها قبل قليل.'], url)


def send_welcome(to, name, lounge, kind='welcome', slug=None):
    paras, url = welcome_parts(name, lounge, slug)
    text, page = email_page(paras + ['مع خالص التقدير،'], 'فتح النظام والدخول' if url else None, url)
    return send_email_ex(to, f'{company_name()} — أهلاً بك في عائلة {system_name()}', text, page, kind=kind)


def after_owner_activated(u):
    """A customer's owner has just created a password from the handover link: send the welcome email (once) and tell the developer."""
    from . import license
    if license.sold_copy():
        return          # a sold copy never sends mail in the developer's name
    if qone('SELECT 1 FROM platform_operators WHERE user_id=?', (u['id'],)):
        return          # the developer's own accounts are not customers
    prefs = mail_prefs()
    t = qone('SELECT name,slug FROM tenants WHERE id=?', (u['tenant_id'],))
    lounge = t['name'] if t else ''
    if prefs.get('welcome_enabled', True) and u.get('email'):
        sent, code = send_welcome(u['email'], u['full_name'], lounge, slug=t['slug'] if t else None)
        if sent:
            run('UPDATE users SET welcome_sent_at=? WHERE id=?', (now(), u['id']))
        audit('welcome_email', 'user', u['id'], new={'sent': bool(sent), 'result': code}, user_id=u['id'], tenant_id=u['tenant_id'])
    notify = (prefs.get('notify_email') or '').strip()
    if prefs.get('notify_enabled') and notify:
        text, page = email_page([f'الزبون {u["full_name"]} فعّل حسابه.', f'الصالة: {lounge}', f'البريد: {u["email"]}'])
        send_email_ex(notify, f'{company_name()} — الزبون {lounge} فعّل حسابه', text, page, kind='owner_notify')


# ---------------------------------------------------------------- settings
@bp.get('/platform/control/mail')
@control_only
def mail_get():
    cfg, p = mail_cfg(), mail_prefs()
    return jsonify({
        'configured': bool(cfg), 'source': cfg['source'] if cfg else None,
        'account': (cfg['user'] or cfg['from']) if cfg else '', 'has_password': bool(cfg and cfg['password']),
        'port': cfg['port'] if cfg else 587,
        'company': company_name(), 'default_company': DEFAULT_COMPANY,
        'welcome_enabled': bool(p.get('welcome_enabled', True)), 'welcome_text': (p.get('welcome_text') or DEFAULT_WELCOME),
        'default_welcome': DEFAULT_WELCOME,
        'notify_enabled': bool(p.get('notify_enabled')), 'notify_email': p.get('notify_email') or '',
        'recent': qall('SELECT id,to_addr,subject,status,error,kind,created_at FROM email_outbox ORDER BY id DESC LIMIT 15'),
        'customers': [{'id': r['id'], 'name': r['name'], 'status': r['status'], 'owner_name': r['owner_name'], 'owner_email': r['owner_email']}
                      for r in _customers()],
    })


@bp.put('/platform/control/mail')
@control_only
def mail_save():
    d = body()
    p = mail_prefs()
    user = (d.get('user') or '').strip()
    pw = re.sub(r'\s+', '', d.get('password') or '')       # Google shows an app password in groups of four letters
    if user:
        user = valid_email(user)
        if pw:
            if not 8 <= len(pw) <= 64 or not pw.isascii():
                raise ApiError('كلمة مرور التطبيق غير صحيحة (16 حرف تعطيها Google)')
            p['password'] = pw
        elif user != p.get('user') or not p.get('password'):
            raise ApiError('اكتب كلمة مرور التطبيق (App Password) من حساب Gmail')
        p['user'] = user
    # Only the fields that were sent change; everything else keeps its stored value.
    if 'port' in d:
        p['port'] = 465 if str(d.get('port')) == '465' else 587
    if 'company' in d:
        p['company'] = (d.get('company') or '').strip()[:60] or DEFAULT_COMPANY
    if 'welcome_enabled' in d:
        p['welcome_enabled'] = bool(d.get('welcome_enabled'))
    if 'welcome_text' in d:
        wt = (d.get('welcome_text') or '').strip()[:1500]
        p['welcome_text'] = wt if wt and wt != DEFAULT_WELCOME else ''
    if 'notify_email' in d:
        notify = (d.get('notify_email') or '').strip()
        p['notify_email'] = valid_email(notify) if notify else ''
    if 'notify_enabled' in d:
        p['notify_enabled'] = bool(d.get('notify_enabled'))
    p['notify_enabled'] = bool(p.get('notify_enabled')) and bool(p.get('notify_email'))
    p.setdefault('port', 587)
    save_mail_prefs(p)
    audit('control_mail_save', 'platform', None, new={'account': p.get('user', ''), 'password_changed': bool(pw), 'port': p['port'],
                                                      'welcome_enabled': bool(p.get('welcome_enabled', True)), 'notify_enabled': p['notify_enabled']}, tenant_id=None)
    return jsonify({'ok': True})


@bp.delete('/platform/control/mail/credentials')
@control_only
def mail_forget():
    p = mail_prefs()
    p.pop('user', None)
    p.pop('password', None)
    save_mail_prefs(p)
    audit('control_mail_forget', 'platform', None, tenant_id=None)
    return jsonify({'ok': True})


def _result(sent, code):
    return {'sent': bool(sent), 'code': code, 'message': 'تم الإرسال.' if sent else MAIL_HELP.get(code, MAIL_HELP['error'])}


@bp.post('/platform/control/mail/test')
@control_only
def mail_test():
    rate_limit('mail_test:' + str(g.user['id']), 10, 3600)
    d = body()
    cfg = mail_cfg()
    to = (d.get('to') or mail_prefs().get('notify_email') or (cfg['user'] if cfg else '') or '').strip()
    to = valid_email(to)
    if d.get('which') == 'welcome':
        sent, code = send_welcome(to, 'اسم المالك', 'اسم الصالة', kind='test')
    else:
        text, page = email_page(['هذه رسالة تجريبية من لوحة التحكم.', 'إذا وصلتك، فبريد Gmail مربوط بالنظام ويشتغل.'])
        sent, code = send_email_ex(to, f'{company_name()} — رسالة تجريبية', text, page, kind='test')
    audit('control_mail_test', 'platform', None, new={'sent': bool(sent), 'result': code}, tenant_id=None)
    return jsonify(_result(sent, code))


# ---------------------------------------------------------------- announcements and private messages
def _message_fields(d):
    subject = (d.get('subject') or '').strip()
    message = (d.get('message') or '').strip()
    if not 3 <= len(subject) <= 120:
        raise ApiError('اكتب عنوان الرسالة (3 إلى 120 حرف)')
    if not 3 <= len(message) <= 4000:
        raise ApiError('اكتب نص الرسالة (حتى 4000 حرف)')
    return subject, message


def _send_to(r, subject, message, kind):
    text, page = email_page([f'أهلاً {r["owner_name"]}،', message])
    return send_email_ex(r['owner_email'], f'{company_name()} — {subject}', text, page, kind=kind)


@bp.post('/platform/control/announce')
@control_only
def announce():
    rate_limit('announce:' + str(g.user['id']), 6, 3600)
    d = body()
    subject, message = _message_fields(d)
    only = None
    if d.get('audience') == 'selected':
        ids = d.get('ids')
        if not isinstance(ids, list) or not ids or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
            raise ApiError('اختر زبوناً واحداً على الأقل')
        only = set(ids)
    rows = _customers(only)
    if d.get('audience') != 'selected':
        rows = [r for r in rows if r['status'] == 'active']
    if not rows:
        raise ApiError('لا يوجد زبائن بريدهم جاهز لاستلام الرسالة')
    if len(rows) > MAX_RECIPIENTS:
        raise ApiError(f'الحد الأعلى {MAX_RECIPIENTS} زبون بالمرة الواحدة')
    if not mail_cfg():
        raise ApiError(MAIL_HELP['not_configured'], 409)
    sent = failed = 0
    stopped = None
    for r in rows:
        ok, code = _send_to(r, subject, message, 'announce')
        if ok:
            sent += 1
        else:
            failed += 1
            if code in ('auth', 'network', 'not_configured'):      # the whole mail setup is broken: stop instead of failing N times
                stopped = code
                break
    audit('control_announce', 'platform', None, new={'recipients': len(rows), 'sent': sent, 'failed': failed, 'subject': subject[:120]}, tenant_id=None)
    return jsonify({'sent': sent, 'failed': failed, 'total': len(rows), 'message': MAIL_HELP.get(stopped) if stopped else None})


@bp.post('/platform/control/message')
@control_only
def private_message():
    rate_limit('private_msg:' + str(g.user['id']), 30, 3600)
    d = body()
    subject, message = _message_fields(d)
    tid = d.get('tenant_id')
    if not isinstance(tid, int) or isinstance(tid, bool):
        raise ApiError('اختر الزبون')
    rows = _customers({tid})
    if not rows:
        raise ApiError('الزبون غير موجود أو ما عنده بريد مالك', 404)
    ok, code = _send_to(rows[0], subject, message, 'private')
    audit('control_private_message', 'tenant', tid, new={'sent': bool(ok), 'subject': subject[:120]}, tenant_id=None)
    return jsonify(_result(ok, code))
