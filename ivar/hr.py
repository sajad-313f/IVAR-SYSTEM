"""HR: employees, documents, attendance, payroll, performance."""
import os
import secrets
from datetime import datetime, timedelta

from flask import Blueprint, current_app, g, jsonify, request, send_from_directory

from .core import (ApiError, STATUSES, T, TZ, audit, body, check_pw, day_range, erase_user, hash_pw, has, iso, local_now, need, norm_name, now, owner_or_dev, rate_limit,
                   now_dt, own, parse, qall, qone, revoke_user_sessions, run, setting, to_int, to_num, today_local,
                   validate_password, require_feature)
from .ops import active_seconds, clean

bp = Blueprint('hr', __name__, url_prefix='/api')


# ================================================================ employees
def _emp(eid):
    return own('employees', eid, 'الموظف')


@bp.get('/employees')
@need('employees', 'view')
def emp_list():
    rows = qall('SELECT e.*,u.email login_email,u.job account_type FROM employees e LEFT JOIN users u ON u.id=e.user_id WHERE e.tenant_id=? AND e.deleted_at IS NULL ORDER BY e.id', (T(),))
    show = request.args.get('all') == '1'
    sal = has('payroll', 'view')
    out = []
    for r in rows:
        if r['status'] in ('hidden', 'archived') and not show:
            continue
        if not sal:
            r.pop('base_salary', None)
        r['status_label'] = STATUSES.get(r['status'])
        r['has_login'] = bool(r['user_id'])
        out.append(r)
    return jsonify({'employees': out})


@bp.post('/employees')
@need('employees', 'create')
def emp_create():
    d = body()
    name = clean(d.get('full_name'))
    if len(name) < 2:
        raise ApiError('اسم الموظف مطلوب')
    account_type = d.get('account_type')
    if account_type not in ('employee', 'cashier'):
        raise ApiError('حدد نوع الحساب: موظف أو كاشير')
    password = d.get('password')
    validate_password(password, T(), 'employee')
    salary = to_int(d.get('base_salary', 0), 'الراتب', 0) if has('payroll', 'edit') else 0
    uid = run("INSERT INTO users(tenant_id,role,job,full_name,name_norm,phone,password_hash,must_change_password,perm_mode,created_at) "
              "VALUES(?,?,?,?,?,?,?,?,?,?)",
              (T(), 'employee', account_type, name, norm_name(name), clean(d.get('phone'), 30), hash_pw(password), 0, 'default', now())).lastrowid
    eid = run('INSERT INTO employees(tenant_id,user_id,full_name,phone,address,job_title,department,base_salary,contract_type,notes,created_at) '
              'VALUES(?,?,?,?,?,?,?,?,?,?,?)',
              (T(), uid, name, clean(d.get('phone'), 30), clean(d.get('address'), 200), clean(d.get('job_title'), 60),
               clean(d.get('department'), 60), salary, clean(d.get('contract_type'), 40), clean(d.get('notes'), 500), now())).lastrowid
    run('INSERT INTO employment_periods(employee_id,applied_on,interviewed_on,accepted_on,hired_on,started_on) VALUES(?,?,?,?,?,?)',
        (eid, d.get('applied_on'), d.get('interviewed_on'), d.get('accepted_on'), d.get('hired_on') or today_local(),
         d.get('started_on') or today_local()))
    audit('employee_create', 'employee', eid, new={'name': name, 'account_type': account_type, 'login': True})
    return jsonify({'id': eid, 'user_id': uid, 'account_type': account_type, 'message': 'تم إنشاء حساب دخول دائم'})


@bp.get('/employees/<int:eid>')
@need('employees', 'view')
def emp_get(eid):
    e = _emp(eid)
    if not has('payroll', 'view'):
        e.pop('base_salary', None)
    e['periods'] = qall('SELECT * FROM employment_periods WHERE employee_id=? ORDER BY id', (eid,))
    e['documents'] = qall('SELECT id,kind,filename,uploaded_at,archived FROM employee_documents WHERE employee_id=? ORDER BY id DESC', (eid,))
    return jsonify({'employee': e})


@bp.patch('/employees/<int:eid>')
@need('employees', 'edit')
def emp_update(eid):
    e = _emp(eid)
    d = body()
    f = {}
    for k, n in (('phone', 30), ('address', 200), ('job_title', 60), ('department', 60), ('contract_type', 40), ('notes', 500)):
        if k in d:
            f[k] = clean(d[k], n)
    if 'full_name' in d and len(clean(d['full_name']).split()) >= 3:
        f['full_name'] = clean(d['full_name'])
    if 'base_salary' in d:
        if not has('payroll', 'edit'):
            raise ApiError('تعديل الراتب يحتاج صلاحية الرواتب', 403)
        f['base_salary'] = to_int(d['base_salary'], 'الراتب', 0)
    if 'status' in d:
        if d['status'] not in ('active', 'suspended', 'hidden', 'archived'):
            raise ApiError('للإنهاء استخدم "إنهاء العمل"')
        f['status'] = d['status']
    if not f:
        raise ApiError('لا تغييرات')
    run('UPDATE employees SET ' + ','.join(f'{k}=?' for k in f) + ' WHERE id=?', (*f.values(), eid))
    if e['user_id']:
        us = {}
        if 'status' in f:
            us['status'] = {'hidden': 'hidden', 'archived': 'archived', 'suspended': 'suspended', 'active': 'active'}[f['status']]
        if 'full_name' in f:
            us['full_name'], us['name_norm'] = f['full_name'], norm_name(f['full_name'])
        if us:
            run('UPDATE users SET ' + ','.join(f'{k}=?' for k in us) + ' WHERE id=?', (*us.values(), e['user_id']))
        if us.get('status', 'active') != 'active':
            revoke_user_sessions(e['user_id'])
    audit('employee_update', 'employee', eid, old={k: e[k] for k in f if k != 'base_salary'},
          new={k: v for k, v in f.items() if k != 'base_salary'}, reason=d.get('reason'))
    return jsonify({'ok': True})


@bp.post('/employees/<int:eid>/terminate')
@need('employees', 'manage')
def emp_terminate(eid):
    e = _emp(eid)
    if e['status'] == 'terminated':
        raise ApiError('الموظف منتهي العمل مسبقاً')
    d = body()
    reason = clean(d.get('reason'), 200)
    if not reason:
        raise ApiError('سبب إنهاء العمل مطلوب')
    last = d.get('last_day') or today_local()
    run("UPDATE employees SET status='terminated' WHERE id=?", (eid,))
    run('UPDATE employment_periods SET ended_on=?,last_day=?,end_reason=? WHERE id=(SELECT MAX(id) FROM employment_periods WHERE employee_id=?)',
        (today_local(), last, reason, eid))
    if e['user_id']:
        run("UPDATE users SET status='terminated' WHERE id=?", (e['user_id'],))
        revoke_user_sessions(e['user_id'])
    audit('employee_terminate', 'employee', eid, reason=reason)
    return jsonify({'ok': True})


def erase_employee_record(eid):
    """Erase what is personal in an HR record (phone, address, notes, photo, uploaded files, salary). The row stays as a
    name-only tombstone, ended and hidden, so old payroll, attendance and invoices keep their history."""
    for d in qall('SELECT stored_name FROM employee_documents WHERE employee_id=?', (eid,)):
        try:
            os.remove(os.path.join(_doc_dir(), os.path.basename(d['stored_name'])))
        except OSError:
            pass
    run('DELETE FROM employee_documents WHERE employee_id=?', (eid,))
    run("UPDATE employees SET status='terminated',deleted_at=?,phone=NULL,address=NULL,notes=NULL,photo=NULL,base_salary=0,"
        "job_title=NULL,department=NULL,contract_type=NULL WHERE id=?", (now(), eid))
    run('UPDATE employment_periods SET ended_on=COALESCE(ended_on,?),end_reason=COALESCE(end_reason,?) WHERE employee_id=?',
        (today_local(), 'حذف نهائي', eid))


@bp.post('/employees/<int:eid>/delete')
@owner_or_dev
def emp_delete(eid):
    """Remove an employee for good (the «الموظفون» page). Needs the owner's own password. The login that belongs to him, if any,
    is erased too; his name stays on old invoices, attendance and payroll, nothing else about him does."""
    rate_limit('edel:%s' % g.user['id'], 10, 600)
    e = _emp(eid)
    if e.get('deleted_at'):
        raise ApiError('هذا الموظف محذوف مسبقاً')
    d = body()
    if not check_pw(str(d.get('password') or ''), g.user['password_hash']):
        raise ApiError('كلمة مرورك غير صحيحة', 403)
    uid = e['user_id']
    if uid:
        u = qone('SELECT id,role FROM users WHERE id=? AND tenant_id=?', (uid, T()))
        if u and uid == g.user['id']:
            raise ApiError('ما تقدر تحذف حسابك أنت', 403)
        if u and u['role'] in ('owner', 'developer_super_admin', 'platform_super_admin'):
            raise ApiError('حساب المالك أو مطوّر النظام لا يُحذف', 403)
        if qone("SELECT 1 FROM cash_registers WHERE tenant_id=? AND user_id=? AND status='open'", (T(), uid)):
            raise ApiError('عنده صندوق مفتوح (دوام شغّال). اطلب منه يسكّر الصندوق أولاً ثم احذفه.')
        erase_user(uid)
    reason = clean(d.get('reason'), 200)
    erase_employee_record(eid)
    run('UPDATE employees SET user_id=NULL WHERE id=?', (eid,))
    audit('employee_delete', 'employee', eid, old={'full_name': e['full_name'], 'job_title': e['job_title']}, reason=reason)
    return jsonify({'ok': True})


@bp.post('/employees/<int:eid>/rehire')
@need('employees', 'manage')
def emp_rehire(eid):
    e = _emp(eid)
    if e['status'] != 'terminated':
        raise ApiError('الموظف ليس منتهي العمل')
    run("UPDATE employees SET status='active' WHERE id=?", (eid,))
    run('INSERT INTO employment_periods(employee_id,hired_on,started_on) VALUES(?,?,?)', (eid, today_local(), today_local()))
    if e['user_id']:
        run("UPDATE users SET status='active' WHERE id=?", (e['user_id'],))
    audit('employee_rehire', 'employee', eid)
    return jsonify({'ok': True})


# ---------------------------------------------------------------- documents
ALLOWED_EXT = {'pdf', 'doc', 'docx', 'jpg', 'jpeg', 'png'}
DOC_KINDS = {'cv', 'certificate', 'contract', 'support', 'warning', 'leave', 'termination', 'photo', 'other'}


def _doc_dir():
    p = os.path.join(current_app.config['UPLOAD_DIR'], str(T()))
    os.makedirs(p, exist_ok=True)
    return p


@bp.post('/employees/<int:eid>/documents')
@need('employees', 'edit')
def doc_upload(eid):
    _emp(eid)
    f = request.files.get('file')
    kind = request.form.get('kind', 'other')
    if not f or not f.filename:
        raise ApiError('اختر ملفاً')
    ext = f.filename.rsplit('.', 1)[-1].lower() if '.' in f.filename else ''
    if ext not in ALLOWED_EXT or kind not in DOC_KINDS:
        raise ApiError('نوع الملف غير مسموح (pdf, doc, docx, jpg, png)')
    stored = secrets.token_hex(16) + '.' + ext
    f.save(os.path.join(_doc_dir(), stored))
    did = run('INSERT INTO employee_documents(tenant_id,employee_id,kind,filename,stored_name,uploaded_by,uploaded_at) VALUES(?,?,?,?,?,?,?)',
              (T(), eid, kind, os.path.basename(f.filename)[:120], stored, g.user['id'], now())).lastrowid
    audit('employee_doc_upload', 'employee', eid, new={'kind': kind, 'file': f.filename})
    return jsonify({'id': did})


@bp.get('/documents/<int:did>')
@need('employees', 'view')
def doc_download(did):
    d = own('employee_documents', did, 'الملف')
    audit('employee_doc_download', 'employee', d['employee_id'], new={'doc': did})
    from .core import commit
    commit()
    return send_from_directory(_doc_dir(), d['stored_name'], as_attachment=True, download_name=d['filename'])


@bp.post('/documents/<int:did>/archive')
@need('employees', 'edit')
def doc_archive(did):
    own('employee_documents', did, 'الملف')
    run('UPDATE employee_documents SET archived=1 WHERE id=?', (did,))
    audit('employee_doc_archive', 'employee_document', did)
    return jsonify({'ok': True})


# ================================================================ attendance
def _my_employee():
    e = qone('SELECT * FROM employees WHERE user_id=? AND tenant_id=?', (g.user['id'], T()))
    if not e:
        raise ApiError('حسابك غير مرتبط بسجل موظف')
    return e


def _local(dt_iso):
    return parse(dt_iso).astimezone(TZ)


@bp.get('/me/attendance')
def my_attendance():
    if not g.get('user'):
        raise ApiError('يجب تسجيل الدخول', 401)
    require_feature('attendance')
    e = qone('SELECT * FROM employees WHERE user_id=? AND tenant_id=?', (g.user['id'], T()))
    if not e:
        return jsonify({'linked': False})
    a = qone('SELECT * FROM attendance WHERE employee_id=? AND work_date=?', (e['id'], today_local()))
    rows = qall('SELECT * FROM attendance WHERE employee_id=? ORDER BY work_date DESC LIMIT 31', (e['id'],))
    return jsonify({'linked': True, 'today': a, 'history': rows})


@bp.post('/me/checkin')
def checkin():
    if not g.get('user'):
        raise ApiError('يجب تسجيل الدخول', 401)
    require_feature('attendance')
    e = _my_employee()
    day = today_local()
    if qone('SELECT 1 FROM attendance WHERE employee_id=? AND work_date=?', (e['id'], day)):
        raise ApiError('سجّلت الحضور اليوم مسبقاً')
    ls = local_now()
    hh, mm = (setting('shift_start') or '16:00').split(':')
    start = ls.replace(hour=int(hh), minute=int(mm), second=0, microsecond=0)
    late = max(0, int((ls - start).total_seconds() // 60) - int(setting('late_grace_minutes') or 0))
    run('INSERT INTO attendance(tenant_id,employee_id,work_date,kind,check_in,late_minutes) VALUES(?,?,?,?,?,?)',
        (T(), e['id'], day, 'present', now(), late))
    audit('attendance_checkin', 'employee', e['id'], new={'late': late})
    return jsonify({'late_minutes': late})


@bp.post('/me/break')
def brk():
    if not g.get('user'):
        raise ApiError('يجب تسجيل الدخول', 401)
    require_feature('attendance')
    e = _my_employee()
    a = qone('SELECT * FROM attendance WHERE employee_id=? AND work_date=? AND check_out IS NULL', (e['id'], today_local()))
    if not a or not a['check_in']:
        raise ApiError('لا يوجد حضور مفتوح')
    if a['break_start']:
        mins = max(0, int((now_dt() - parse(a['break_start'])).total_seconds() // 60))
        run('UPDATE attendance SET break_start=NULL,break_minutes=break_minutes+? WHERE id=?', (mins, a['id']))
        return jsonify({'on_break': False, 'break_minutes': a['break_minutes'] + mins})
    run('UPDATE attendance SET break_start=? WHERE id=?', (now(), a['id']))
    return jsonify({'on_break': True})


@bp.post('/me/checkout')
def checkout():
    if not g.get('user'):
        raise ApiError('يجب تسجيل الدخول', 401)
    require_feature('attendance')
    e = _my_employee()
    a = qone('SELECT * FROM attendance WHERE employee_id=? AND work_date=? AND check_out IS NULL', (e['id'], today_local()))
    if not a or not a['check_in']:
        raise ApiError('لا يوجد حضور مفتوح')
    brk_min = a['break_minutes']
    if a['break_start']:
        brk_min += max(0, int((now_dt() - parse(a['break_start'])).total_seconds() // 60))
    worked = int((now_dt() - parse(a['check_in'])).total_seconds() // 60) - brk_min
    ot = max(0, worked - int(float(setting('shift_hours') or 8) * 60))
    run('UPDATE attendance SET check_out=?,break_start=NULL,break_minutes=?,overtime_minutes=? WHERE id=?',
        (now(), brk_min, ot, a['id']))
    audit('attendance_checkout', 'employee', e['id'], new={'worked_min': worked, 'overtime': ot})
    return jsonify({'worked_minutes': worked, 'overtime_minutes': ot})


@bp.get('/attendance')
@need('attendance', 'view')
def att_list():
    month = request.args.get('month') or today_local()[:7]
    day = request.args.get('date')
    sql = ('SELECT a.*,e.full_name FROM attendance a JOIN employees e ON e.id=a.employee_id WHERE a.tenant_id=? AND ')
    if day:
        rows = qall(sql + 'a.work_date=? ORDER BY e.full_name', (T(), day))
    else:
        rows = qall(sql + 'substr(a.work_date,1,7)=? ORDER BY a.work_date DESC,e.full_name', (T(), month))
    return jsonify({'attendance': rows})


@bp.get('/attendance/summary')
@need('attendance', 'view')
def att_summary():
    month = request.args.get('month') or today_local()[:7]
    rows = qall("SELECT e.id,e.full_name,"
                "SUM(a.kind='present') present,SUM(a.kind='absent') absent,SUM(a.kind='leave') leave,"
                "COALESCE(SUM(a.late_minutes),0) late,COALESCE(SUM(a.overtime_minutes),0) overtime "
                "FROM employees e LEFT JOIN attendance a ON a.employee_id=e.id AND substr(a.work_date,1,7)=? "
                "WHERE e.tenant_id=? AND e.deleted_at IS NULL AND e.status IN ('active','suspended') GROUP BY e.id ORDER BY e.full_name", (month, T()))
    return jsonify({'month': month, 'summary': rows})


@bp.post('/attendance')
@need('attendance', 'create')
def att_manual():
    d = body()
    e = _emp(d.get('employee_id'))
    kind = d.get('kind')
    if kind not in ('absent', 'leave', 'present'):
        raise ApiError('النوع: absent / leave / present')
    day = d.get('work_date') or today_local()
    if qone('SELECT 1 FROM attendance WHERE employee_id=? AND work_date=?', (e['id'], day)):
        raise ApiError('يوجد سجل لهذا اليوم، عدّله بدل الإضافة')
    aid = run('INSERT INTO attendance(tenant_id,employee_id,work_date,kind,note) VALUES(?,?,?,?,?)',
              (T(), e['id'], day, kind, clean(d.get('note'), 200))).lastrowid
    audit('attendance_manual', 'attendance', aid, new=d)
    return jsonify({'id': aid})


@bp.patch('/attendance/<int:aid>')
@need('attendance', 'edit')
def att_edit(aid):
    a = own('attendance', aid, 'السجل')
    d = body()
    f = {}
    for k in ('late_minutes', 'overtime_minutes', 'break_minutes'):
        if k in d:
            f[k] = to_int(d[k], k, 0)
    if d.get('kind') in ('absent', 'leave', 'present'):
        f['kind'] = d['kind']
    if 'note' in d:
        f['note'] = clean(d['note'], 200)
    if not f:
        raise ApiError('لا تغييرات')
    run('UPDATE attendance SET ' + ','.join(f'{k}=?' for k in f) + ' WHERE id=?', (*f.values(), aid))
    audit('attendance_edit', 'attendance', aid, old={k: a[k] for k in f}, new=f, reason=d.get('reason'))
    return jsonify({'ok': True})


# ================================================================ payroll
def _month(m):
    try:
        datetime.strptime(m, '%Y-%m')
    except (TypeError, ValueError):
        raise ApiError('الشهر بصيغة YYYY-MM')
    return m


@bp.get('/payroll')
@need('payroll', 'view')
def payroll_list():
    m = _month(request.args.get('month') or today_local()[:7])
    rows = qall('SELECT p.*,e.full_name FROM payroll p JOIN employees e ON e.id=p.employee_id WHERE p.tenant_id=? AND p.month=? ORDER BY e.full_name', (T(), m))
    adj = qall('SELECT a.*,e.full_name FROM payroll_adjustments a JOIN employees e ON e.id=a.employee_id WHERE a.tenant_id=? AND a.month=? ORDER BY a.id', (T(), m))
    return jsonify({'month': m, 'payroll': rows, 'adjustments': adj})


@bp.post('/payroll/adjustments')
@need('payroll', 'create')
def payroll_adjust():
    d = body()
    e = _emp(d.get('employee_id'))
    m = _month(d.get('month'))
    kind = d.get('kind')
    if kind not in ('bonus', 'deduction', 'advance'):
        raise ApiError('النوع: bonus / deduction / advance')
    if qone("SELECT 1 FROM payroll WHERE employee_id=? AND month=? AND status='paid'", (e['id'], m)):
        raise ApiError('الراتب مدفوع لهذا الشهر')
    amt = to_int(d.get('amount'), 'المبلغ', 1)
    aid = run('INSERT INTO payroll_adjustments(tenant_id,employee_id,month,kind,amount,note,created_by,created_at) VALUES(?,?,?,?,?,?,?,?)',
              (T(), e['id'], m, kind, amt, clean(d.get('note'), 200), g.user['id'], now())).lastrowid
    audit('payroll_adjustment', 'employee', e['id'], new={'month': m, 'kind': kind, 'amount': amt})
    return jsonify({'id': aid})


@bp.post('/payroll/generate')
@need('payroll', 'create')
def payroll_generate():
    m = _month(body().get('month'))
    mult = to_num(setting('overtime_multiplier') or 1.5, 'مضاعف الإضافي', 1)
    shift_h = to_num(setting('shift_hours') or 8, 'ساعات الدوام', 1)
    n = 0
    for e in qall("SELECT * FROM employees WHERE tenant_id=? AND status IN ('active','suspended')", (T(),)):
        if qone("SELECT 1 FROM payroll WHERE employee_id=? AND month=? AND status='paid'", (e['id'], m)):
            continue
        adj = {r['kind']: r['s'] for r in qall('SELECT kind,SUM(amount) s FROM payroll_adjustments WHERE employee_id=? AND month=? GROUP BY kind', (e['id'], m))}
        ot_min = qone("SELECT COALESCE(SUM(overtime_minutes),0) s FROM attendance WHERE employee_id=? AND substr(work_date,1,7)=?", (e['id'], m))['s']
        hourly = e['base_salary'] / (30 * shift_h)
        ot = int(round(ot_min / 60 * hourly * mult))
        bonus, ded, adv = adj.get('bonus', 0), adj.get('deduction', 0), adj.get('advance', 0)
        net = e['base_salary'] + bonus + ot - ded - adv
        run('INSERT INTO payroll(tenant_id,employee_id,month,base,bonus,overtime,deductions,advances,net) VALUES(?,?,?,?,?,?,?,?,?) '
            'ON CONFLICT(employee_id,month) DO UPDATE SET base=excluded.base,bonus=excluded.bonus,overtime=excluded.overtime,'
            'deductions=excluded.deductions,advances=excluded.advances,net=excluded.net',
            (T(), e['id'], m, e['base_salary'], bonus, ot, ded, adv, net))
        n += 1
    audit('payroll_generate', 'payroll', m, new={'employees': n})
    return jsonify({'generated': n})


@bp.post('/payroll/<int:pid>/pay')
@need('payroll', 'approve')
def payroll_pay(pid):
    p = own('payroll', pid, 'كشف الراتب')
    if p['status'] == 'paid':
        raise ApiError('مدفوع مسبقاً')
    run("UPDATE payroll SET status='paid',paid_at=?,paid_by=? WHERE id=?", (now(), g.user['id'], pid))
    audit('payroll_pay', 'payroll', pid, new={'net': p['net'], 'month': p['month']})
    return jsonify({'ok': True})


# ================================================================ ratings & performance
@bp.post('/ratings')
@need('employees', 'manage')
def rating_set():
    d = body()
    e = _emp(d.get('employee_id'))
    m = _month(d.get('month'))
    vals = {}
    for k in ('satisfaction', 'quality'):
        if d.get(k) is not None:
            v = to_int(d[k], k, 0)
            if v > 10:
                raise ApiError('التقييم من 0 إلى 10')
            vals[k] = v
    if not vals:
        raise ApiError('أدخل تقييماً')
    run('INSERT INTO employee_ratings(tenant_id,employee_id,month,satisfaction,quality,rated_by) VALUES(?,?,?,?,?,?) '
        'ON CONFLICT(employee_id,month) DO UPDATE SET satisfaction=COALESCE(?,satisfaction),quality=COALESCE(?,quality),rated_by=?',
        (T(), e['id'], m, vals.get('satisfaction'), vals.get('quality'), g.user['id'],
         vals.get('satisfaction'), vals.get('quality'), g.user['id']))
    audit('employee_rating', 'employee', e['id'], new={'month': m, **vals})
    return jsonify({'ok': True})


def period_range(period, anchor=None):
    try:
        a = datetime.strptime(anchor or today_local(), '%Y-%m-%d')
    except ValueError:
        raise ApiError('تاريخ غير صالح')
    if period == 'daily':
        s, e = a, a
    elif period == 'weekly':
        s, e = a - timedelta(days=6), a
    elif period == 'monthly':
        s = a.replace(day=1)
        e = (s.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    elif period == 'quarterly':
        q = (a.month - 1) // 3 * 3 + 1
        s = a.replace(month=q, day=1)
        e = (s.replace(day=28) + timedelta(days=95)).replace(day=1) - timedelta(days=1) if q == 10 else \
            s.replace(month=q + 3, day=1) - timedelta(days=1)
    elif period == 'yearly':
        s, e = a.replace(month=1, day=1), a.replace(month=12, day=31)
    else:
        raise ApiError('الفترة: daily / weekly / monthly / quarterly / yearly')
    return s.strftime('%Y-%m-%d'), e.strftime('%Y-%m-%d')


def performance_data(d1, d2):
    """Per-employee metrics from real records. Only completed, non-refunded orders with a real user attribution count."""
    a, b = day_range(d1, d2)
    emps = qall("SELECT e.id,e.full_name,e.user_id FROM employees e WHERE e.tenant_id=? AND e.status IN ('active','suspended') AND e.user_id IS NOT NULL", (T(),))
    months = {m for m in (d1[:7], d2[:7])}
    out = []
    for e in emps:
        uid = e['user_id']
        o = qone("SELECT COUNT(*) n,COALESCE(SUM(total),0) s FROM orders WHERE tenant_id=? AND user_id=? AND status='completed' "
                 "AND completed_at>=? AND completed_at<?", (T(), uid, a, b))
        cost = qone("SELECT COALESCE(SUM(oi.qty*oi.cost),0) c FROM order_items oi JOIN orders o ON o.id=oi.order_id WHERE o.tenant_id=? "
                    "AND o.user_id=? AND o.status='completed' AND o.completed_at>=? AND o.completed_at<?", (T(), uid, a, b))['c']
        cats = {r['cat']: r['s'] for r in qall(
            "SELECT COALESCE(c.name,oi.department) cat,SUM(oi.qty*oi.price) s FROM order_items oi JOIN orders o ON o.id=oi.order_id "
            "LEFT JOIN products p ON p.id=oi.product_id LEFT JOIN categories c ON c.id=p.category_id WHERE o.tenant_id=? AND o.user_id=? "
            "AND o.status='completed' AND o.completed_at>=? AND o.completed_at<? AND oi.kind='product' GROUP BY cat", (T(), uid, a, b))}
        addon = qone("SELECT COALESCE(SUM(oi.qty*oi.price),0) s FROM order_items oi JOIN orders o ON o.id=oi.order_id WHERE o.tenant_id=? "
                     "AND o.user_id=? AND o.status='completed' AND o.source='session' AND oi.kind='product' AND o.completed_at>=? "
                     "AND o.completed_at<?", (T(), uid, a, b))['s']
        sess = qall("SELECT * FROM game_sessions WHERE tenant_id=? AND user_id=? AND started_at>=? AND started_at<?", (T(), uid, a, b))
        gh = sum(active_seconds(s) for s in sess if s['status'] == 'ended') / 3600
        ext = sum(s['extensions'] for s in sess)
        res = qone('SELECT COUNT(*) n FROM reservations WHERE tenant_id=? AND user_id=? AND created_at>=? AND created_at<?', (T(), uid, a, b))['n']
        newc = qone('SELECT COUNT(*) n FROM customers WHERE tenant_id=? AND created_by=? AND created_at>=? AND created_at<?', (T(), uid, a, b))['n']
        att = qall('SELECT * FROM attendance WHERE employee_id=? AND work_date>=? AND work_date<=?', (e['id'], d1, d2))
        present = [x for x in att if x['kind'] == 'present']
        absent = sum(1 for x in att if x['kind'] == 'absent')
        hrs = 0
        for x in present:
            if x['check_in'] and x['check_out']:
                hrs += max(0, (parse(x['check_out']) - parse(x['check_in'])).total_seconds() / 3600 - x['break_minutes'] / 60)
        late = sum(x['late_minutes'] for x in present)
        rt = qall('SELECT satisfaction,quality FROM employee_ratings WHERE employee_id=? AND month IN (%s)' % ','.join('?' * len(months)),
                  (e['id'], *months))
        sat = [r['satisfaction'] for r in rt if r['satisfaction'] is not None]
        qual = [r['quality'] for r in rt if r['quality'] is not None]
        out.append({'employee_id': e['id'], 'name': e['full_name'], 'invoices': o['n'], 'sales': o['s'],
                    'profit': int(o['s'] - cost), 'avg_invoice': int(o['s'] / o['n']) if o['n'] else 0,
                    'by_category': cats, 'additional_sales': int(addon), 'sessions': len(sess), 'gaming_hours': round(gh, 2),
                    'extensions': ext, 'reservations': res, 'new_customers': newc,
                    'attraction': len(sess) + res + newc, 'days_present': len(present), 'days_absent': absent,
                    'late_minutes': late, 'worked_hours': round(hrs, 1),
                    'satisfaction': round(sum(sat) / len(sat), 1) if sat else None,
                    'quality': round(sum(qual) / len(qual), 1) if qual else None})
    _score(out)
    return out


def _score(rows):
    try:
        import json
        w = json.loads(setting('perf_weights'))
    except Exception:  # noqa: BLE001
        w = {'sales': 30, 'attraction': 25, 'additional': 15, 'satisfaction': 10, 'attendance': 10, 'quality': 10}

    def rate(r, key):  # per worked hour when attendance exists, so different hours are compared fairly
        return r[key] / r['worked_hours'] if r['worked_hours'] >= 1 else r[key]

    def rel(key):
        vals = [rate(r, key) for r in rows]
        mx = max(vals) if vals else 0
        return [(v / mx * 100) if mx > 0 else 0 for v in vals]
    s_sales, s_prof, s_attr, s_add = rel('sales'), rel('profit'), rel('attraction'), rel('additional_sales')
    for i, r in enumerate(rows):
        comp = {'sales': (s_sales[i] + s_prof[i]) / 2, 'attraction': s_attr[i], 'additional': s_add[i]}
        if r['satisfaction'] is not None:
            comp['satisfaction'] = r['satisfaction'] * 10
        if r['quality'] is not None:
            comp['quality'] = r['quality'] * 10
        days = r['days_present'] + r['days_absent']
        if days:
            comp['attendance'] = max(0, min(100, r['days_present'] / days * 100 - min(30, r['late_minutes'] / max(1, r['days_present']))))
        tw = sum(w.get(k, 0) for k in comp)
        r['score'] = round(sum(w.get(k, 0) * v for k, v in comp.items()) / tw, 1) if tw else 0
        r['score_parts'] = {k: round(v, 1) for k, v in comp.items()}
        r['attendance_score'] = round(comp['attendance'], 1) if 'attendance' in comp else None
        r['normalized_by_hours'] = r['worked_hours'] >= 1


RANK_KEYS = {'sales': 'sales', 'profit': 'profit', 'customers': 'attraction', 'sessions': 'sessions',
             'gaming_hours': 'gaming_hours', 'extensions': 'extensions', 'additional_sales': 'additional_sales',
             'satisfaction': 'satisfaction', 'attendance': 'attendance_score', 'overall': 'score'}


@bp.get('/performance')
@need('reports', 'view')
def performance():
    period = request.args.get('period', 'monthly')
    d1, d2 = period_range(period, request.args.get('date'))
    rows = performance_data(d1, d2)
    by = request.args.get('by', 'overall')
    if by not in RANK_KEYS:
        raise ApiError('معيار ترتيب غير صالح')
    k = RANK_KEYS[by]
    rows.sort(key=lambda r: (r[k] is None, -(r[k] or 0)))
    for i, r in enumerate(rows, 1):
        r['rank'] = i
    return jsonify({'from': d1, 'to': d2, 'period': period, 'by': by, 'rows': rows,
                    'note': 'يُحتسب فقط البيع الموثّق باسم الموظف للطلبات المكتملة غير الملغاة وغير المسترجعة بالكامل. '
                            'النتيجة مؤشر للمراجعة وليست حكماً أو عقوبة.'})


@bp.post('/performance/bonus')
@need('payroll', 'approve')
def performance_bonus():
    d = body()
    e = _emp(d.get('employee_id'))
    m = _month(d.get('month'))
    amt = to_int(d.get('amount'), 'المبلغ', 1)
    if qone("SELECT 1 FROM payroll WHERE employee_id=? AND month=? AND status='paid'", (e['id'], m)):
        raise ApiError('الراتب مدفوع لهذا الشهر')
    aid = run('INSERT INTO payroll_adjustments(tenant_id,employee_id,month,kind,amount,source,note,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?)',
              (T(), e['id'], m, 'bonus', amt, 'performance', clean(d.get('note'), 200) or 'مكافأة أداء', g.user['id'], now())).lastrowid
    audit('performance_bonus', 'employee', e['id'], new={'month': m, 'amount': amt})
    return jsonify({'id': aid})
