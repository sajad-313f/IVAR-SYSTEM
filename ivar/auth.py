"""Authentication, account self-service, users and permissions."""
import os
import secrets
from datetime import timedelta

from flask import Blueprint, current_app, g, jsonify, make_response, request

from .core import (system_name, ACTIONS, ACTION_LABELS, JOBS, MODULES, ROLES, STATUSES, role_label, ApiError, T, audit, body, check_pw,
                   client_ip, commit, create_session, erase_user, hash_pw, has, iso, login_required, make_token, norm_name,
                   now, now_dt, owner_or_dev, perms_of, qall, qone, rate_limit, revoke_user_sessions, run,
                   default_paper, mail_configured, password_min, seed_categories, send_email, send_link_email, set_cookie, session_cookie_name, setting, use_token, valid_email, validate_password)

bp = Blueprint('auth', __name__, url_prefix='/api')
LOCK_AFTER = 8


def public_user(u):
    preview = bool(g.get('user') and g.user['id'] == u['id'] and getattr(g, 'preview_tenant_id', None))
    p = g.perms if preview else perms_of(u)
    role = 'owner' if preview else u['role']
    view = {'id': u['id'], 'role': role, 'job': u.get('job'), 'role_label': role_label({**u, 'role': role}), 'full_name': u['full_name'],
            'email': u['email'], 'email_verified': bool(u['email_verified']), 'phone': u['phone'],
            'status': u['status'], 'must_change_password': bool(u['must_change_password']),
            'perms': {m: sorted(a) for m, a in p.items()}, 'tenant_id': T() if preview else u['tenant_id'],
            'is_platform_operator': bool(not preview and qone('SELECT 1 FROM platform_operators WHERE user_id=?', (u['id'],))),
            'is_preview': preview}
    if preview:
        view['preview_tenant_name'] = getattr(g, 'preview_tenant_name', '')
    return view


# ---------------------------------------------------------------- setup (first run)
@bp.get('/status')
def status():
    n = qone('SELECT COUNT(*) c FROM users')['c']
    from . import license
    return jsonify({'needs_setup': n == 0, 'smtp_configured': mail_configured(),
                    'setup_token_required': True, 'build': current_app.config.get('BUILD', ''), 'license': license.summary()})


@bp.post('/setup')
def setup():
    """One-time first-run: creates the lounge, the Owner and (optionally) the Developer Super Admin."""
    if qone('SELECT COUNT(*) c FROM users')['c']:
        raise ApiError('تم إعداد النظام مسبقاً', 403)
    from . import license
    lic = license.require_active()          # a sold copy must be activated first; the lounge and owner names then come from the code
    rate_limit('setup:' + client_ip(), 10, 600)
    d = body()
    expected = os.environ.get('IVAR_SETUP_TOKEN', '')
    if not expected or not secrets.compare_digest(str(d.get('setup_token', '')), expected):
        raise ApiError('رمز الإعداد غير صحيح', 403)
    email = valid_email(d.get('owner_email'))
    name = (lic['owner'] if lic else d.get('owner_name') or '').strip()      # a sold copy: the owner's name is the one in the activation code
    if len(name) < 3:
        raise ApiError('اسم المالك مطلوب')
    pw = d.get('owner_password')
    validate_password(pw)
    lounge = (d.get('lounge_name') or 'IVAR GAMING').strip()[:80]
    if lic:
        lounge = lic['venue'].strip()[:80]
    tid = run('INSERT INTO tenants(name,slug,status,plan,created_at) VALUES(?,?,?,?,?)',
              (lounge, 'main', 'active', 'owner', now())).lastrowid
    run('INSERT INTO branches(tenant_id,name) VALUES(?,?)', (tid, 'الفرع الرئيسي'))
    run('INSERT INTO warehouses(tenant_id,name) VALUES(?,?)', (tid, 'المخزن الرئيسي'))
    seed_categories(tid)
    run('INSERT INTO settings(tenant_id,key,value) VALUES(?,?,?)', (tid, 'business_name', lounge))
    uid = run('INSERT INTO users(tenant_id,role,email,email_verified,full_name,name_norm,phone,password_hash,created_at) '
              'VALUES(?,?,?,?,?,?,?,?,?)',
              (tid, 'owner', email, 0, name, norm_name(name), d.get('owner_phone'), hash_pw(pw), now())).lastrowid
    audit('setup_owner', 'user', uid, new={'email': email, 'role': 'owner'}, user_id=uid, tenant_id=tid)
    verify_sent, _ = send_link_email(email, f'{system_name()} — تأكيد البريد الإلكتروني', f'مرحباً {name}، اضغط الزر لتأكيد بريدك الإلكتروني.',
                                     'تأكيد البريد', 'verify', make_token(uid, 'email_verify', hours=48), 'الرابط صالح 48 ساعة ويعمل مرة واحدة.')
    dev_email = (d.get('developer_email') or '').strip()
    dev_link = None
    if dev_email:
        dev_email = valid_email(dev_email)
        dev_name = (d.get('developer_name') or 'مطوّر النظام').strip()
        did = run('INSERT INTO users(tenant_id,role,email,email_verified,full_name,name_norm,password_hash,'
                  'must_change_password,created_at) VALUES(?,?,?,?,?,?,?,?,?)',
                  (tid, 'developer_super_admin', dev_email, 0, dev_name, norm_name(dev_name),
                   hash_pw(secrets.token_urlsafe(24)), 1, now())).lastrowid
        audit('setup_developer', 'user', did, new={'email': dev_email, 'role': 'developer_super_admin'},
              user_id=uid, tenant_id=tid)
        tok = make_token(did, 'password_reset', hours=72)
        sent, link = send_link_email(dev_email, f'{system_name()} — تفعيل حساب مطوّر النظام', 'تم إنشاء حساب مطوّر النظام لك. اضغط الزر لتعيين كلمة مرورك.',
                                     'تعيين كلمة المرور', 'reset', tok, 'الرابط صالح 72 ساعة ويعمل مرة واحدة.')
        if not sent:
            dev_link = link
    commit()
    return jsonify({'ok': True, 'verification_email_sent': verify_sent, 'developer_link': dev_link,
                    'note': None if verify_sent else 'لم يُضبط البريد (SMTP) بعد؛ لن يصل رابط التأكيد حتى يُضبط.'})


# ---------------------------------------------------------------- login / logout
@bp.post('/login')
def login():
    d = body()
    ident = (d.get('identifier') or '').strip()
    uid = d.get('user_id')
    pw = d.get('password') or ''
    if not pw or not (ident or uid not in (None, '')):
        raise ApiError('أدخل الاسم أو البريد وكلمة المرور')
    rate_limit('login:' + client_ip(), 30, 300)
    if uid not in (None, ''):
        # chosen from the staff list on the login screen: only while the owner keeps that list switched on,
        # and never for platform / developer accounts (those sign in with their email)
        try:
            uid = int(uid) if not isinstance(uid, bool) else 0
        except (TypeError, ValueError):
            uid = 0
        ident = '#%d' % uid
        cands = [u for u in qall("SELECT * FROM users WHERE id=? AND role IN ('owner','manager','employee')", (uid,))
                 if u['tenant_id'] and (not getattr(g, 'route_tenant_id', None) or u['tenant_id'] == g.route_tenant_id)
                 and setting('login_show_staff', u['tenant_id']) == '1']
    elif '@' in ident:
        cands = qall('SELECT * FROM users WHERE lower(email)=? ', (ident.lower(),))
        if getattr(g, 'route_tenant_id', None):
            cands = [u for u in cands if u['tenant_id'] == g.route_tenant_id
                     and not qone('SELECT 1 FROM platform_operators WHERE user_id=?', (u['id'],))]
    else:
        tenants = qall("SELECT id FROM tenants WHERE status='active'")
        slug = (getattr(g, 'route_tenant_slug', None) or d.get('lounge') or '').strip()
        if slug:
            t = qone('SELECT id FROM tenants WHERE slug=?', (slug,))
            tenants = [t] if t else []
        elif len(tenants) > 1:
            raise ApiError('حدد رمز الصالة')
        cands = []
        for t in tenants:
            cands += qall("SELECT * FROM users WHERE tenant_id=? AND name_norm=? AND role IN ('employee','manager')",
                          (t['id'], norm_name(ident)))
    chosen = None
    fail_user = None
    for u in cands:
        fail_user = fail_user or u
        if u['locked_until'] and u['locked_until'] > now():
            continue
        if check_pw(pw, u['password_hash']):
            chosen = u
            break
    if chosen is None:
        for u in cands:
            n = u['failed_logins'] + 1
            lock = None
            if n >= LOCK_AFTER:
                lock = iso(now_dt() + timedelta(minutes=15))
                n = 0
            run('UPDATE users SET failed_logins=?,locked_until=? WHERE id=?', (n, lock, u['id']))
        audit('login_failed', 'user', fail_user['id'] if fail_user else None, new={'identifier': ident[:60]},
              tenant_id=fail_user['tenant_id'] if fail_user else None)
        commit()
        raise ApiError('بيانات الدخول غير صحيحة', 401)
    u = chosen
    if u['status'] != 'active':
        raise ApiError('هذا الحساب غير نشط: ' + STATUSES.get(u['status'], ''), 403)
    if u['role'] == 'owner' and u['must_change_password']:
        raise ApiError('أكمل تأكيد بريدك وإنشاء كلمة المرور من الرسالة المرسلة إليك أولاً', 403)
    if u['tenant_id']:
        t = qone('SELECT status FROM tenants WHERE id=?', (u['tenant_id'],))
        if t and t['status'] != 'active':
            raise ApiError('اشتراك هذه الصالة موقوف', 403)
    run('UPDATE users SET failed_logins=0,locked_until=NULL,last_login=? WHERE id=?', (now(), u['id']))
    tok, csrf = create_session(u['id'])
    g.user = u
    audit('login', 'user', u['id'], user_id=u['id'], tenant_id=u['tenant_id'])
    commit()
    resp = make_response(jsonify({'user': public_user(u), 'csrf': csrf}))
    set_cookie(resp, tok)
    return resp


@bp.get('/login/staff')
def login_staff():
    """Names for the login-screen picker (never emails). Empty unless the owner switched the list on in Settings."""
    rate_limit('ls:' + client_ip(), 60, 300)
    tenants = qall("SELECT id,name,slug FROM tenants WHERE status='active' ORDER BY id")
    slug = (getattr(g, 'route_tenant_slug', None) or request.args.get('lounge') or '').strip()
    if slug:
        tenants = [t for t in tenants if t['slug'] == slug]
    elif tenants:
        # The root login belongs to the original (primary) installation.
        # Customer tenants share this database, so multiple active tenants must
        # not disable the employee picker for the primary owner's login screen.
        tenants = tenants[:1]
    if len(tenants) != 1:
        return jsonify({'enabled': False, 'staff': [], 'business_name': 'IVAR GAMING'})
    t = tenants[0]
    # The login screen is public, so expose only the tenant's display name (never settings or account data).
    business_name = setting('business_name', t['id']) or t['name'] or 'IVAR GAMING'
    if setting('login_show_staff', t['id']) != '1':
        return jsonify({'enabled': False, 'staff': [], 'lounge': t['name'], 'business_name': business_name})
    rows = qall("SELECT id,full_name,role,job FROM users WHERE tenant_id=? AND status='active' AND deleted_at IS NULL AND role IN ('owner','manager','employee') "
                "ORDER BY CASE role WHEN 'owner' THEN 0 WHEN 'manager' THEN 1 ELSE 2 END, full_name COLLATE NOCASE, id", (t['id'],))
    return jsonify({'enabled': True, 'lounge': t['name'], 'business_name': business_name,
                    'staff': [{'id': r['id'], 'name': r['full_name'], 'role': r['role'], 'role_label': role_label(r)} for r in rows]})


@bp.post('/logout')
def logout():
    if g.get('sess'):
        run('UPDATE sessions SET revoked=1 WHERE id=?', (g.sess['id'],))
    resp = make_response(jsonify({'ok': True}))
    slug = request.environ.get('ivar.tenant_slug')
    resp.delete_cookie(session_cookie_name(), path=('/c/' + slug) if slug else '/')
    return resp


@bp.get('/me')
@login_required
def me():
    tid = T()
    t = (qone('SELECT name,slug FROM tenants WHERE id=?', (tid,)) or {}) if tid else {}
    pr = {'print_paper': default_paper(tid), 'receipt_header': setting('receipt_header', tid) or '', 'receipt_footer': setting('receipt_footer', tid)} if tid else {}
    return jsonify({'user': public_user(g.user), 'csrf': g.sess['csrf'], 'business_name': t.get('name'), 'slug': t.get('slug'),
                    'password_min': password_min(tid, g.user['role']), **pr})


# ---------------------------------------------------------------- account self-service
@bp.patch('/account/profile')
@login_required
def update_profile():
    d = body()
    name = (d.get('full_name') or g.user['full_name']).strip()
    if len(name) < 3:
        raise ApiError('الاسم قصير جداً')
    if g.user['role'] == 'employee' and name != g.user['full_name']:
        raise ApiError('تغيير اسم الموظف يتم من المالك')
    run('UPDATE users SET full_name=?,name_norm=?,phone=? WHERE id=?',
        (name, norm_name(name), (d.get('phone') or '').strip() or None, g.user['id']))
    audit('profile_update', 'user', g.user['id'], old={'full_name': g.user['full_name'], 'phone': g.user['phone']},
          new={'full_name': name, 'phone': d.get('phone')})
    return jsonify({'ok': True})


@bp.post('/account/password')
@login_required
def change_password():
    d = body()
    rate_limit('pw:%s' % g.user['id'], 10, 600)
    if not check_pw(d.get('current_password') or '', g.user['password_hash']):
        raise ApiError('كلمة المرور الحالية غير صحيحة', 403)
    validate_password(d.get('new_password'), g.user['tenant_id'], g.user['role'])
    if d.get('new_password') == d.get('current_password'):
        raise ApiError('اختر كلمة مرور مختلفة عن الحالية')
    run('UPDATE users SET password_hash=?,must_change_password=0 WHERE id=?', (hash_pw(d['new_password']), g.user['id']))
    revoke_user_sessions(g.user['id'], except_id=g.sess['id'])
    audit('password_change', 'user', g.user['id'])
    if g.user['email']:
        send_email(g.user['email'], f'{system_name()} — تم تغيير كلمة المرور',
                   'تم تغيير كلمة مرور حسابك. إن لم تكن أنت، تواصل مع المالك فوراً.')
    return jsonify({'ok': True})


@bp.post('/account/email/request')
@login_required
def email_request():
    d = body()
    if not g.user['email']:
        raise ApiError('هذا الحساب لا يعتمد على البريد')
    rate_limit('em:%s' % g.user['id'], 5, 3600)
    if not check_pw(d.get('current_password') or '', g.user['password_hash']):
        raise ApiError('كلمة المرور غير صحيحة', 403)
    new = valid_email(d.get('new_email'))
    if qone('SELECT id FROM users WHERE lower(email)=?', (new,)):
        raise ApiError('هذا البريد مستخدم')
    tok = make_token(g.user['id'], 'email_change', new_email=new, hours=24)
    sent, _ = send_link_email(new, f'{system_name()} — تأكيد البريد الجديد', 'لتأكيد تغيير بريد حسابك إلى هذا العنوان اضغط الزر.',
                              'تأكيد البريد الجديد', 'confirm-email', tok, 'الرابط صالح 24 ساعة ويعمل مرة واحدة.')
    audit('email_change_requested', 'user', g.user['id'], new={'new_email': new})
    if not sent:
        raise ApiError('تعذر إرسال رسالة التأكيد (البريد غير مضبوط). لم يتغير البريد القديم.', 503)
    return jsonify({'ok': True, 'message': 'أُرسل رابط التأكيد إلى البريد الجديد. يبقى البريد القديم فعالاً حتى التأكيد.'})


@bp.post('/account/email/confirm')
def email_confirm():
    t = use_token(body().get('token'), 'email_change')
    u = qone('SELECT * FROM users WHERE id=?', (t['user_id'],))
    if qone('SELECT id FROM users WHERE lower(email)=? AND id!=?', (t['new_email'], u['id'])):
        raise ApiError('هذا البريد مستخدم')
    old = u['email']
    run('UPDATE users SET email=?,email_verified=1 WHERE id=?', (t['new_email'], u['id']))
    revoke_user_sessions(u['id'])
    audit('email_changed', 'user', u['id'], old={'email': old}, new={'email': t['new_email']},
          user_id=u['id'], tenant_id=u['tenant_id'])
    if old:
        send_email(old, f'{system_name()} — تم تغيير البريد', f'تم تغيير بريد الحساب إلى {t["new_email"]}.')
    return jsonify({'ok': True})


@bp.post('/account/email/verify')
def email_verify():
    t = use_token(body().get('token'), 'email_verify')
    u = qone('SELECT id,tenant_id,role,email,full_name,must_change_password FROM users WHERE id=?', (t['user_id'],))
    route_tenant_id = getattr(g, 'route_tenant_id', None)
    if not u or (route_tenant_id is not None and u['tenant_id'] != route_tenant_id):
        raise ApiError('رابط التأكيد لا يخص هذه النسخة', 403)
    run('UPDATE users SET email_verified=1 WHERE id=?', (u['id'],))
    setup_sent = False
    setup_link = None
    setup_required = bool(u['role'] == 'owner' and u['must_change_password'])
    if setup_required:
        # Email ownership is proven first; only then issue the one-time password-creation link.
        run("UPDATE email_tokens SET used_at=? WHERE user_id=? AND kind='password_reset' AND used_at IS NULL",
            (now(), u['id']))
        reset_token = make_token(u['id'], 'password_reset', hours=72)
        setup_sent, setup_link = send_link_email(
            u['email'], f'{system_name()} — إنشاء كلمة مرور حسابك',
            f'تم تأكيد بريدك بنجاح، {u["full_name"]}. اضغط الرابط لإنشاء كلمة مرورك الخاصة.',
            'إنشاء كلمة المرور', 'reset', reset_token,
            'الرابط صالح 72 ساعة ويعمل مرة واحدة فقط.')
    audit('email_verified', 'user', u['id'], user_id=u['id'], tenant_id=u['tenant_id'])
    return jsonify({'ok': True, 'password_setup_required': setup_required,
                    'password_setup_sent': bool(setup_sent),
                    'password_setup_link': None if setup_sent else setup_link})


@bp.post('/account/email/resend')
@login_required
def email_resend():
    if g.user['email_verified'] or not g.user['email']:
        raise ApiError('البريد مؤكد مسبقاً')
    rate_limit('rs:%s' % g.user['id'], 3, 3600)
    tok = make_token(g.user['id'], 'email_verify', hours=48)
    sent, _ = send_link_email(g.user['email'], f'{system_name()} — تأكيد البريد', 'اضغط الزر لتأكيد بريدك الإلكتروني.',
                              'تأكيد البريد', 'verify', tok, 'الرابط صالح 48 ساعة ويعمل مرة واحدة.')
    if not sent:
        raise ApiError('تعذر إرسال رسالة التأكيد: تأكد أن البريد (SMTP) وعنوان الموقع (IVAR_BASE_URL) مضبوطان على الخادم', 503)
    return jsonify({'ok': True})


@bp.get('/account/sessions')
@login_required
def my_sessions():
    rows = qall('SELECT id,created_at,last_seen,ip,user_agent FROM sessions WHERE user_id=? AND revoked=0 AND expires_at>? '
                'ORDER BY last_seen DESC', (g.user['id'], now()))
    for r in rows:
        r['current'] = r['id'] == g.sess['id']
    return jsonify({'sessions': rows})


@bp.post('/account/sessions/revoke-others')
@login_required
def revoke_others():
    revoke_user_sessions(g.user['id'], except_id=g.sess['id'])
    audit('sessions_revoked_others', 'user', g.user['id'])
    return jsonify({'ok': True})


@bp.delete('/account/sessions/<int:sid>')
@login_required
def revoke_one(sid):
    run('UPDATE sessions SET revoked=1 WHERE id=? AND user_id=?', (sid, g.user['id']))
    return jsonify({'ok': True})


# ---------------------------------------------------------------- customer owner account setup
@bp.post('/account/owner-setup')
def owner_account_setup():
    """One-time customer invitation: verify the email and let its owner choose a password in one step."""
    d = body()
    token = use_token(d.get('token'), 'email_verify')
    u = qone('SELECT * FROM users WHERE id=?', (token['user_id'],))
    route_tenant_id = getattr(g, 'route_tenant_id', None)
    if not u or u['role'] != 'owner' or not u['tenant_id']:
        raise ApiError('رابط إنشاء الحساب غير صالح', 403)
    if route_tenant_id is not None and u['tenant_id'] != route_tenant_id:
        raise ApiError('رابط إنشاء الحساب لا يخص هذه النسخة', 403)
    if u['status'] != 'active':
        raise ApiError('حساب المالك غير نشط', 403)
    tenant = qone('SELECT status FROM tenants WHERE id=?', (u['tenant_id'],))
    if not tenant or tenant['status'] != 'active':
        raise ApiError('نسخة الزبون غير مفعّلة', 403)
    validate_password(d.get('new_password'), u['tenant_id'], 'owner')
    run('UPDATE users SET email_verified=1,password_hash=?,must_change_password=0,failed_logins=0,locked_until=NULL WHERE id=?',
        (hash_pw(d['new_password']), u['id']))
    run("UPDATE email_tokens SET used_at=? WHERE user_id=? AND kind IN ('email_verify','password_reset') AND used_at IS NULL",
        (now(), u['id']))
    revoke_user_sessions(u['id'])
    audit('owner_account_setup', 'user', u['id'], new={'email_verified': True}, user_id=u['id'], tenant_id=u['tenant_id'])
    if not u.get('welcome_sent_at'):
        try:       # the welcome email must never block or undo the account setup
            from . import control
            control.after_owner_activated(u)
        except Exception:  # noqa: BLE001
            current_app.logger.exception('welcome email step failed')
    return jsonify({'ok': True, 'email_verified': True, 'password_created': True})


# ---------------------------------------------------------------- password recovery
@bp.post('/password/forgot')
def forgot():
    d = body()
    rate_limit('fg:' + client_ip(), 5, 3600)
    email = (d.get('email') or '').strip().lower()
    u = qone("SELECT * FROM users WHERE lower(email)=? AND status='active'", (email,)) if email else None
    if u:
        tok = make_token(u['id'], 'password_reset', hours=1)
        send_link_email(u['email'], f'{system_name()} — استعادة كلمة المرور', 'وصلنا طلب لاستعادة كلمة مرور حسابك. اضغط الزر لتعيين كلمة جديدة.',
                        'تعيين كلمة مرور جديدة', 'reset', tok, 'الرابط صالح ساعة واحدة ويعمل مرة واحدة.')
        audit('password_reset_requested', 'user', u['id'], user_id=u['id'], tenant_id=u['tenant_id'])
    return jsonify({'ok': True, 'message': 'إن كان البريد مسجلاً فسيصلك رابط الاستعادة.'})


@bp.post('/password/reset')
def reset():
    d = body()
    t = use_token(d.get('token'), 'password_reset')   # a failed check below rolls this back, so the link stays usable
    u = qone('SELECT * FROM users WHERE id=?', (t['user_id'],))
    route_tenant_id = getattr(g, 'route_tenant_id', None)
    if route_tenant_id is not None and u['tenant_id'] != route_tenant_id:
        raise ApiError('رابط إعادة التعيين لا يخص هذه النسخة', 403)
    if u['role'] == 'owner' and not u['email_verified']:
        raise ApiError('أكد بريدك الإلكتروني أولاً قبل إنشاء كلمة المرور', 403)
    validate_password(d.get('new_password'), u['tenant_id'], u['role'])
    first_time = u['role'] == 'owner' and bool(u['must_change_password']) and not u.get('welcome_sent_at')   # the owner finishing the handover link
    run('UPDATE users SET password_hash=?,must_change_password=0,failed_logins=0,locked_until=NULL '
        'WHERE id=?', (hash_pw(d['new_password']), u['id']))
    revoke_user_sessions(u['id'])
    audit('password_reset', 'user', u['id'], user_id=u['id'], tenant_id=u['tenant_id'])
    if first_time:
        try:       # the welcome email must never block or undo a password change
            from . import control
            control.after_owner_activated(u)
        except Exception:  # noqa: BLE001
            current_app.logger.exception('welcome email step failed')
    return jsonify({'ok': True})


# ---------------------------------------------------------------- user management (owner / developer)
def _manageable(uid):
    u = qone('SELECT * FROM users WHERE id=? AND tenant_id=? AND deleted_at IS NULL', (uid, T()))
    if not u:
        raise ApiError('المستخدم غير موجود', 404)
    if u['role'] == 'owner' and g.user['role'] != 'owner':
        raise ApiError('لا يمكن تعديل حساب المالك', 403)
    if u['role'] == 'developer_super_admin' and g.user['role'] not in ('owner', 'developer_super_admin'):
        raise ApiError('غير مسموح', 403)
    return u


@bp.get('/users')
@owner_or_dev
def users_list():
    rows = qall('SELECT id,role,job,full_name,email,email_verified,phone,status,perm_mode,last_login,created_at '
                'FROM users WHERE tenant_id=? AND deleted_at IS NULL ORDER BY id', (T(),))
    for r in rows:
        r['role_label'] = role_label(r)
        r['status_label'] = STATUSES.get(r['status'])
    return jsonify({'users': rows, 'modules': MODULES, 'actions': ACTION_LABELS, 'roles': {**ROLES, **JOBS}, 'statuses': STATUSES})


@bp.post('/users')
@owner_or_dev
def users_create():
    d = body()
    role = d.get('role')
    if role not in ('manager', 'employee', 'cashier', 'developer_super_admin'):
        raise ApiError('الدور غير صالح')
    job = None
    if role in ('employee', 'cashier'):
        job = 'cashier' if role == 'cashier' else 'employee'
        role = 'employee'
    if role == 'developer_super_admin' and g.user['role'] not in ('owner', 'developer_super_admin'):
        raise ApiError('غير مسموح', 403)
    name = (d.get('full_name') or '').strip()
    if len(name) < 3:
        raise ApiError('الاسم مطلوب (الاسم الثلاثي للموظف)')
    email = valid_email(d['email']) if (d.get('email') or role != 'employee') else None
    if email and qone('SELECT id FROM users WHERE lower(email)=?', (email,)):
        raise ApiError('البريد مستخدم')
    link = None
    if role == 'employee':
        pw = d.get('password')
        validate_password(pw, T(), 'employee')
        must = 0
    else:
        pw = secrets.token_urlsafe(24)
        must = 1
    uid = run('INSERT INTO users(tenant_id,role,job,email,email_verified,full_name,name_norm,phone,password_hash,'
              'must_change_password,perm_mode,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
              (T(), role, job, email, 0, name, norm_name(name), d.get('phone'), hash_pw(pw), must,
               'custom' if role == 'manager' else 'default', now())).lastrowid
    if role == 'manager':                       # a new manager starts with payment allowed; the owner trims the rest from «الصلاحيات»
        run("INSERT OR IGNORE INTO user_permissions(user_id,module,actions) VALUES(?,?,?)", (uid, 'checkout', 'view,create'))
    if role != 'employee':
        tok = make_token(uid, 'password_reset', hours=72)
        sent, l = send_link_email(email, f'{system_name()} — تفعيل حسابك', 'تم إنشاء حساب لك. اضغط الزر لتعيين كلمة مرورك.',
                                  'تعيين كلمة المرور', 'reset', tok, 'الرابط صالح 72 ساعة ويعمل مرة واحدة.')
        if not sent:
            link = l
    audit('user_create', 'user', uid, new={'role': role, 'job': job, 'full_name': name, 'email': email})
    return jsonify({'id': uid, 'setup_link': link,
                    'note': 'سلّم الرابط لصاحب الحساب مباشرة فقط' if link else None})


@bp.patch('/users/<int:uid>')
@owner_or_dev
def users_update(uid):
    u = _manageable(uid)
    d = body()
    new = {}
    if 'status' in d:
        if d['status'] not in STATUSES:
            raise ApiError('الحالة غير صالحة')
        if u['role'] in ('owner', 'developer_super_admin') and d['status'] != 'active':
            raise ApiError('لا يمكن إيقاف حساب المالك أو مطوّر النظام من هنا', 403)
        new['status'] = d['status']
    if 'full_name' in d and len(d['full_name'].strip()) >= 3:
        new['full_name'] = d['full_name'].strip()
        new['name_norm'] = norm_name(d['full_name'])
    if 'phone' in d:
        new['phone'] = d['phone']
    if not new:
        raise ApiError('لا تغييرات')
    run('UPDATE users SET ' + ','.join(f'{k}=?' for k in new) + ' WHERE id=?', (*new.values(), uid))
    if new.get('status', 'active') != 'active':
        revoke_user_sessions(uid)
    audit('user_update', 'user', uid, old={k: u[k] for k in new}, new=new, reason=d.get('reason'))
    return jsonify({'ok': True})


@bp.post('/users/<int:uid>/delete')
@owner_or_dev
def users_delete(uid):
    """Remove a staff account for good. The login, the password, the e-mail, the permissions and every open session are erased and cannot be restored.
    The row itself stays as a tombstone (name only) so old invoices, shift reports and the audit log still say who served the customer."""
    rate_limit('udel:%s' % g.user['id'], 10, 600)
    u = _manageable(uid)
    d = body()
    if uid == g.user['id']:
        raise ApiError('ما تقدر تحذف حسابك أنت', 403)
    if u['role'] in ('owner', 'developer_super_admin', 'platform_super_admin'):
        raise ApiError('حساب المالك أو مطوّر النظام لا يُحذف', 403)
    if not check_pw(str(d.get('password') or ''), g.user['password_hash']):
        raise ApiError('كلمة مرورك غير صحيحة', 403)
    if qone("SELECT 1 FROM cash_registers WHERE tenant_id=? AND user_id=? AND status='open'", (T(), uid)):
        raise ApiError('عنده صندوق مفتوح (دوام شغّال). اطلب منه يسكّر الصندوق أولاً ثم احذفه.')
    reason = (d.get('reason') or '').strip()[:200] or None
    erase_user(uid)
    from .hr import erase_employee_record
    for e in qall('SELECT id FROM employees WHERE user_id=? AND tenant_id=?', (uid, T())):     # the «الموظفون» record goes with the login
        erase_employee_record(e['id'])
    audit('user_delete', 'user', uid, old={'full_name': u['full_name'], 'role': role_label(u), 'email': u['email']}, reason=reason)
    return jsonify({'ok': True})


@bp.post('/users/<int:uid>/reset-password')
@owner_or_dev
def users_reset_pw(uid):
    u = _manageable(uid)
    if u['role'] in ('owner', 'developer_super_admin'):
        raise ApiError('يستخدم هذا الحساب "نسيت كلمة المرور" عبر بريده', 403)
    pw = body().get('password')
    validate_password(pw, u['tenant_id'], u['role'])
    run('UPDATE users SET password_hash=?,must_change_password=0,failed_logins=0,locked_until=NULL WHERE id=?',
        (hash_pw(pw), uid))
    revoke_user_sessions(uid)
    audit('user_password_reset', 'user', uid)
    return jsonify({'ok': True})


@bp.post('/users/<int:uid>/revoke-sessions')
@owner_or_dev
def users_revoke(uid):
    _manageable(uid)
    revoke_user_sessions(uid)
    audit('user_sessions_revoked', 'user', uid)
    return jsonify({'ok': True})


@bp.get('/users/<int:uid>/permissions')
@owner_or_dev
def perms_get(uid):
    u = _manageable(uid)
    return jsonify({'perms': {m: sorted(a) for m, a in perms_of(u).items()}, 'modules': MODULES,
                    'actions': ACTION_LABELS})


@bp.put('/users/<int:uid>/permissions')
@owner_or_dev
def perms_set(uid):
    u = _manageable(uid)
    if u['role'] in ('owner', 'developer_super_admin'):
        raise ApiError('صلاحيات هذا الحساب كاملة ولا تُعدَّل', 403)
    if u['role'] == 'employee':
        raise ApiError('صلاحيات الموظف والكاشير ثابتة حسب نوع الحساب ولا يمكن توسيعها يدوياً', 403)
    d = body().get('perms')
    if not isinstance(d, dict):
        raise ApiError('الصلاحيات غير صالحة')
    old = {m: sorted(a) for m, a in perms_of(u).items()}
    run('DELETE FROM user_permissions WHERE user_id=?', (uid,))
    run("UPDATE users SET perm_mode='custom' WHERE id=?", (uid,))
    for m, acts in d.items():
        acts = [a for a in acts if a in ACTIONS]
        if m in MODULES and acts:
            run('INSERT INTO user_permissions VALUES(?,?,?)', (uid, m, ','.join(acts)))
    audit('permissions_set', 'user', uid, old=old, new=d)
    return jsonify({'ok': True})
