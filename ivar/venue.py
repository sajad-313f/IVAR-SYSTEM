"""Venue features: kitchen/bar screen, timed bookings (+ public online booking), tournaments (+ public pages),
CRM segments with WhatsApp click-to-send, loyalty redemption, cash boxes, extra reports and CSV import."""
import csv
import io
import json
import math
import random
import re
from datetime import datetime, timedelta

from flask import Blueprint, g, jsonify, request

from .core import (TZ, ApiError, T, audit, body, client_ip, has, iso, local_now, need, now, now_dt, own, parse, qall, qone,
                   rate_limit, require_feature, require_tenant_feature, run, setting, to_int, today_local)
from .ops import DEPTS, _order, clean, norm_birthday, recalc

bp = Blueprint('venue', __name__, url_prefix='/api')

PREP = ('new', 'preparing', 'ready', 'served')


# ================================================================ helpers
def _local_dt(date, time_):
    try:
        return datetime.strptime(f'{date} {time_}', '%Y-%m-%d %H:%M').replace(tzinfo=TZ)
    except (TypeError, ValueError):
        raise ApiError('التاريخ أو الوقت غير صالح')


def wa_number(phone):
    """Digits for https://wa.me/<number> (Iraq default). None when the number cannot be a valid mobile."""
    d = re.sub(r'\D', '', phone or '')
    if d.startswith('00'):
        d = d[2:]
    if d.startswith('964'):
        pass
    elif d.startswith('0'):
        d = '964' + d[1:]
    elif len(d) == 10 and d.startswith('7'):
        d = '964' + d
    return d if 10 <= len(d) <= 15 else None


def _tenant_by_slug(slug):
    t = qone("SELECT id,name FROM tenants WHERE slug=? AND status='active'", (slug or 'main',))
    if not t:
        raise ApiError('الصالة غير موجودة', 404)
    return t


# ================================================================ kitchen / bar screen
@bp.get('/kitchen')
@need('kitchen', 'view')
def kitchen_list():
    dept = request.args.get('dept')
    sql = ("SELECT i.id,i.order_id,i.name,i.qty,i.note,i.department,i.prep_status,i.sent_at,o.number,o.note onote,o.source,"
           "o.created_at ocreated,COALESCE((SELECT d.name FROM devices d WHERE d.id=o.device_id),(SELECT d.name FROM game_sessions s JOIN devices d "
           "ON d.id=s.device_id WHERE s.order_id=o.id ORDER BY s.id DESC LIMIT 1)) device_name FROM order_items i JOIN orders o ON o.id=i.order_id "
           "WHERE o.tenant_id=? AND i.kind='product' AND i.prep_status!='served' "
           "AND ((i.sent_batch IS NOT NULL AND o.status IN ('open','completed','cancel_requested')) OR (o.source='qr' AND o.status='open')) ")
    args = [T()]
    if dept:
        if dept not in DEPTS:
            raise ApiError('قسم غير صالح')
        sql += 'AND i.department=? '
        args.append(dept)
    orders = {}
    for r in qall(sql + 'ORDER BY COALESCE(i.sent_at,o.created_at),i.id', args):
        o = orders.setdefault(r['order_id'], {'order_id': r['order_id'], 'number': r['number'], 'device_name': r['device_name'],
                                              'label': (r['onote'] or '') if r['source'] == 'qr' else '', 'since': r['sent_at'] or r['ocreated'], 'items': []})
        o['items'].append({k: r[k] for k in ('id', 'name', 'qty', 'note', 'department', 'prep_status')})
    return jsonify({'orders': list(orders.values()), 'departments': DEPTS})


@bp.post('/kitchen/items/<int:iid>/status')
@need('kitchen', 'edit')
def kitchen_status(iid):
    st = body().get('status')
    if st not in PREP:
        raise ApiError('حالة غير صالحة')
    it = qone('SELECT i.id,i.prep_status FROM order_items i JOIN orders o ON o.id=i.order_id WHERE i.id=? AND o.tenant_id=? AND i.kind=?',
              (iid, T(), 'product'))
    if not it:
        raise ApiError('البند غير موجود', 404)
    run('UPDATE order_items SET prep_status=?,prep_at=? WHERE id=?', (st, now(), iid))
    audit('kitchen_status', 'order_item', iid, old={'status': it['prep_status']}, new={'status': st})
    return jsonify({'ok': True})


# ================================================================ bookings
def _booking_conflict(tid, device_id, a, b, exclude=None):
    sql = ("SELECT id FROM reservations WHERE tenant_id=? AND device_id=? AND status IN ('confirmed','pending') "
           "AND starts_at IS NOT NULL AND starts_at<? AND ends_at>?")
    args = [tid, device_id, b, a]
    if exclude:
        sql += ' AND id!=?'
        args.append(exclude)
    return qone(sql, args)


def _slot(d):
    date, tm = d.get('date'), d.get('time')
    mins = to_int(d.get('minutes', 60), 'المدة بالدقائق', 15)
    if mins > 720:
        raise ApiError('الحد الأقصى للحجز 12 ساعة')
    start = _local_dt(date, tm)
    return start, start + timedelta(minutes=mins), mins


def _booking_row(r):
    a, b = parse(r['starts_at']), parse(r['ends_at'])
    r['minutes'] = int((b - a).total_seconds() // 60)
    return r


BOOK_SQL = ("SELECT r.id,r.device_id,d.name device_name,d.kind,r.customer_id,COALESCE(c.name,r.guest_name) who,"
            "COALESCE(c.phone,r.guest_phone) phone,r.starts_at,r.ends_at,r.status,r.source,r.note FROM reservations r "
            "JOIN devices d ON d.id=r.device_id LEFT JOIN customers c ON c.id=r.customer_id ")


@bp.get('/bookings')
@need('bookings', 'view')
def bookings_list():
    from .core import day_range
    d1 = request.args.get('from') or today_local()
    d2 = request.args.get('to') or (local_now() + timedelta(days=14)).strftime('%Y-%m-%d')
    a, b = day_range(d1, d2)
    sql, args = BOOK_SQL + 'WHERE r.tenant_id=? AND r.starts_at IS NOT NULL AND r.starts_at>=? AND r.starts_at<? ', [T(), a, b]
    st = request.args.get('status')
    if st:
        sql += 'AND r.status=? '
        args.append(st)
    rows = [_booking_row(r) for r in qall(sql + 'ORDER BY r.starts_at LIMIT 500', args)]
    pending = qone("SELECT COUNT(*) c FROM reservations WHERE tenant_id=? AND status='pending' AND starts_at IS NOT NULL", (T(),))['c']
    return jsonify({'bookings': rows, 'pending': pending})


def _check_slot(tid, dev, start, end, exclude=None):
    if dev['status'] in ('broken', 'maintenance'):
        raise ApiError('الجهاز معطّل ولا يمكن حجزه')
    if iso(start) < iso(now_dt() - timedelta(minutes=5)):
        raise ApiError('وقت الحجز في الماضي')
    if _booking_conflict(tid, dev['id'], iso(start), iso(end), exclude):
        raise ApiError('يوجد حجز آخر على هذا الجهاز بنفس الوقت')


@bp.post('/bookings')
@need('bookings', 'create')
def bookings_create():
    d = body()
    dev = own('devices', d.get('device_id'), 'الجهاز', 'AND active=1')
    start, end, _ = _slot(d)
    _check_slot(T(), dev, start, end)
    cust = own('customers', d['customer_id'], 'العميل') if d.get('customer_id') else None
    gname = clean(d.get('guest_name'), 60)
    if not cust and not gname:
        raise ApiError('اختر عميلاً أو اكتب اسم الحاجز')
    rid = run("INSERT INTO reservations(tenant_id,device_id,customer_id,guest_name,guest_phone,note,status,source,starts_at,ends_at,user_id,created_at) "
              "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", (T(), dev['id'], cust['id'] if cust else None, gname or None, clean(d.get('guest_phone'), 30) or None,
                                                  clean(d.get('note'), 200), 'confirmed', 'staff', iso(start), iso(end), g.user['id'], now())).lastrowid
    audit('booking_create', 'booking', rid, new={'device': dev['name'], 'starts_at': iso(start)})
    return jsonify({'id': rid})


@bp.patch('/bookings/<int:rid>')
@need('bookings', 'edit')
def bookings_update(rid):
    b = own('reservations', rid, 'الحجز', 'AND starts_at IS NOT NULL')
    if b['status'] not in ('confirmed', 'pending'):
        raise ApiError('لا يمكن تعديل حجز بحالة: ' + b['status'])
    d = body()
    dev = own('devices', d.get('device_id', b['device_id']), 'الجهاز', 'AND active=1')
    if 'date' in d or 'time' in d or 'minutes' in d:
        loc = parse(b['starts_at']).astimezone(TZ)
        cur = int((parse(b['ends_at']) - parse(b['starts_at'])).total_seconds() // 60)
        start, end, _ = _slot({'date': d.get('date', loc.strftime('%Y-%m-%d')), 'time': d.get('time', loc.strftime('%H:%M')), 'minutes': d.get('minutes', cur)})
    else:
        start, end = parse(b['starts_at']), parse(b['ends_at'])
    _check_slot(T(), dev, start, end, exclude=rid)
    run('UPDATE reservations SET device_id=?,starts_at=?,ends_at=?,note=? WHERE id=?',
        (dev['id'], iso(start), iso(end), clean(d.get('note', b['note']), 200), rid))
    audit('booking_update', 'booking', rid, new={k: d[k] for k in d if k in ('device_id', 'date', 'time', 'minutes', 'note')})
    return jsonify({'ok': True})


@bp.post('/bookings/<int:rid>/<action>')
@need('bookings', 'edit')
def bookings_action(rid, action):
    new = {'confirm': 'confirmed', 'cancel': 'cancelled', 'noshow': 'noshow', 'arrived': 'completed'}.get(action)
    if not new:
        raise ApiError('إجراء غير معروف', 404)
    b = own('reservations', rid, 'الحجز', 'AND starts_at IS NOT NULL')
    allowed = {'confirmed': ('pending',), 'cancelled': ('pending', 'confirmed'), 'noshow': ('confirmed',), 'completed': ('confirmed',)}[new]
    if b['status'] not in allowed:
        raise ApiError('لا يمكن تنفيذ الإجراء على حجز بحالة: ' + b['status'])
    run('UPDATE reservations SET status=? WHERE id=?', (new, rid))
    audit('booking_' + action, 'booking', rid)
    return jsonify({'ok': True})


@bp.get('/public/booking-info')
def public_booking_info():
    t = _tenant_by_slug(request.args.get('lounge'))
    require_tenant_feature(t['id'], 'bookings')
    rows = qall("SELECT id,name,kind,hourly_rate FROM devices WHERE tenant_id=? AND active=1 AND status NOT IN ('broken','maintenance') ORDER BY kind,name", (t['id'],))
    return jsonify({'lounge': t['name'], 'devices': rows, 'hours': setting('business_hours', t['id'])})


@bp.post('/public/booking')
def public_booking():
    rate_limit('book:' + client_ip(), 6, 3600)
    d = body()
    t = _tenant_by_slug(d.get('lounge'))
    require_tenant_feature(t['id'], 'bookings')
    dev = qone('SELECT * FROM devices WHERE id=? AND tenant_id=? AND active=1', (d.get('device_id'), t['id']))
    if not dev:
        raise ApiError('الجهاز غير موجود', 404)
    name, phone = clean(d.get('name'), 60), clean(d.get('phone'), 30)
    if len(name) < 2 or not wa_number(phone):
        raise ApiError('اكتب اسمك ورقم هاتف صحيح')
    start, end, _ = _slot(d)
    _check_slot(t['id'], dev, start, end)
    if qone("SELECT COUNT(*) c FROM reservations WHERE tenant_id=? AND status='pending' AND guest_phone=?", (t['id'], phone))['c'] >= 2:
        raise ApiError('لديك طلبات حجز بانتظار التأكيد. انتظر رد الصالة.')
    rid = run("INSERT INTO reservations(tenant_id,device_id,guest_name,guest_phone,status,source,starts_at,ends_at,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
              (t['id'], dev['id'], name, phone, 'pending', 'online', iso(start), iso(end), now())).lastrowid
    audit('booking_online', 'booking', rid, tenant_id=t['id'], user_id=None)
    return jsonify({'id': rid, 'message': 'وصل طلب حجزك. سيؤكده الموظف قريباً.'})


# ================================================================ tournaments
def _seed_order(size):
    order = [1]
    while len(order) < size:
        n = len(order) * 2
        order = [x for s in order for x in (s, n + 1 - s)]
    return order


def _round_name(r, total):
    left = total - r
    return {0: 'النهائي', 1: 'نصف النهائي', 2: 'ربع النهائي'}.get(left, f'الدور {r}')


def _tournament(tid):
    return own('tournaments', tid, 'البطولة')


def _t_view(t, public=False):
    players = qall('SELECT id,customer_id,name,phone,seed,paid,source FROM tournament_players WHERE tournament_id=? ORDER BY id', (t['id'],))
    names = {p['id']: p['name'] for p in players}
    ms = qall('SELECT * FROM tournament_matches WHERE tournament_id=? ORDER BY round,pos', (t['id'],))
    total = max((m['round'] for m in ms), default=0)
    rounds = {}
    for m in ms:
        m['p1_name'], m['p2_name'] = names.get(m['p1']), names.get(m['p2'])
        rounds.setdefault(m['round'], []).append(m)
    out = {'tournament': {**t, 'players_count': len(players), 'champion_name': names.get(t['champion_id'])},
           'rounds': [{'round': r, 'name': _round_name(r, total), 'matches': v} for r, v in sorted(rounds.items())]}
    out['players'] = [{k: v for k, v in p.items() if k not in ('phone', 'customer_id', 'paid', 'source')} for p in players] if public else players
    return out


@bp.get('/tournaments')
@need('tournaments', 'view')
def tournaments_list():
    rows = qall("SELECT t.*,(SELECT COUNT(*) FROM tournament_players p WHERE p.tournament_id=t.id) players_count,"
                "(SELECT name FROM tournament_players p WHERE p.id=t.champion_id) champion_name FROM tournaments t WHERE t.tenant_id=? ORDER BY t.id DESC LIMIT 100", (T(),))
    return jsonify({'tournaments': rows})


@bp.post('/tournaments')
@need('tournaments', 'create')
def tournaments_create():
    d = body()
    name = clean(d.get('name'), 80)
    if not name:
        raise ApiError('اسم البطولة مطلوب')
    mx = to_int(d.get('max_players', 16), 'عدد اللاعبين', 2)
    if mx > 128:
        raise ApiError('الحد الأقصى 128 لاعباً')
    starts = None
    if d.get('date'):
        starts = iso(_local_dt(d['date'], d.get('time') or '18:00'))
    tid = run('INSERT INTO tournaments(tenant_id,name,game,rules,starts_at,entry_fee,prize,max_players,is_public,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
              (T(), name, clean(d.get('game'), 60), clean(d.get('rules'), 1000), starts, to_int(d.get('entry_fee', 0), 'رسم الاشتراك', 0),
               clean(d.get('prize'), 120), mx, 1 if d.get('is_public', True) else 0, g.user['id'], now())).lastrowid
    audit('tournament_create', 'tournament', tid, new={'name': name})
    return jsonify({'id': tid})


@bp.get('/tournaments/<int:tid>')
@need('tournaments', 'view')
def tournaments_get(tid):
    return jsonify(_t_view(_tournament(tid)))


@bp.patch('/tournaments/<int:tid>')
@need('tournaments', 'edit')
def tournaments_update(tid):
    t = _tournament(tid)
    d = body()
    if d.get('status') == 'cancelled':
        if t['status'] in ('finished', 'cancelled'):
            raise ApiError('البطولة منتهية')
        run("UPDATE tournaments SET status='cancelled' WHERE id=?", (tid,))
        audit('tournament_cancel', 'tournament', tid)
        return jsonify({'ok': True})
    if t['status'] != 'open':
        raise ApiError('لا يمكن تعديل بطولة بدأت')
    for k, n in (('name', 80), ('game', 60), ('rules', 1000), ('prize', 120)):
        if k in d:
            run(f'UPDATE tournaments SET {k}=? WHERE id=?', (clean(d[k], n), tid))
    if 'entry_fee' in d:
        run('UPDATE tournaments SET entry_fee=? WHERE id=?', (to_int(d['entry_fee'], 'رسم الاشتراك', 0), tid))
    if 'max_players' in d:
        mx = to_int(d['max_players'], 'عدد اللاعبين', 2)
        if mx > 128 or mx < qone('SELECT COUNT(*) c FROM tournament_players WHERE tournament_id=?', (tid,))['c']:
            raise ApiError('العدد غير مناسب لعدد المسجلين')
        run('UPDATE tournaments SET max_players=? WHERE id=?', (mx, tid))
    if 'is_public' in d:
        run('UPDATE tournaments SET is_public=? WHERE id=?', (1 if d['is_public'] else 0, tid))
    audit('tournament_update', 'tournament', tid, new=d)
    return jsonify({'ok': True})


@bp.post('/tournaments/<int:tid>/players')
@need('tournaments', 'create')
def tournament_add_player(tid):
    t = _tournament(tid)
    if t['status'] != 'open':
        raise ApiError('التسجيل مغلق')
    d = body()
    cust = own('customers', d['customer_id'], 'العميل') if d.get('customer_id') else None
    name = cust['name'] if cust else clean(d.get('name'), 60)
    if not name:
        raise ApiError('اسم اللاعب مطلوب')
    if qone('SELECT COUNT(*) c FROM tournament_players WHERE tournament_id=?', (tid,))['c'] >= t['max_players']:
        raise ApiError('اكتمل عدد اللاعبين')
    if cust and qone('SELECT 1 FROM tournament_players WHERE tournament_id=? AND customer_id=?', (tid, cust['id'])):
        raise ApiError('اللاعب مسجّل مسبقاً')
    pid = run('INSERT INTO tournament_players(tenant_id,tournament_id,customer_id,name,phone,paid,source,created_at) VALUES(?,?,?,?,?,?,?,?)',
              (T(), tid, cust['id'] if cust else None, name, (cust['phone'] if cust else clean(d.get('phone'), 30)) or None,
               1 if d.get('paid') else 0, 'staff', now())).lastrowid
    audit('tournament_player_add', 'tournament', tid, new={'player': name})
    return jsonify({'id': pid})


@bp.patch('/tournaments/<int:tid>/players/<int:pid>')
@need('tournaments', 'edit')
def tournament_player_update(tid, pid):
    _tournament(tid)
    p = own('tournament_players', pid, 'اللاعب', f'AND tournament_id={int(tid)}')
    run('UPDATE tournament_players SET paid=? WHERE id=?', (1 if body().get('paid') else 0, p['id']))
    return jsonify({'ok': True})


@bp.delete('/tournaments/<int:tid>/players/<int:pid>')
@need('tournaments', 'edit')
def tournament_player_remove(tid, pid):
    t = _tournament(tid)
    if t['status'] != 'open':
        raise ApiError('لا يمكن حذف لاعب بعد بدء البطولة')
    own('tournament_players', pid, 'اللاعب', f'AND tournament_id={int(tid)}')
    run('DELETE FROM tournament_players WHERE id=?', (pid,))
    audit('tournament_player_remove', 'tournament', tid, new={'player_id': pid})
    return jsonify({'ok': True})


def _advance(tid, m, winner):
    """Put the winner into the next round's slot; finish the tournament after the final."""
    nxt = qone('SELECT * FROM tournament_matches WHERE tournament_id=? AND round=? AND pos=?', (tid, m['round'] + 1, m['pos'] // 2))
    if not nxt:
        run("UPDATE tournaments SET status='finished',champion_id=? WHERE id=?", (winner, tid))
        return
    col = 'p1' if m['pos'] % 2 == 0 else 'p2'
    run(f'UPDATE tournament_matches SET {col}=? WHERE id=?', (winner, nxt['id']))
    nxt = qone('SELECT * FROM tournament_matches WHERE id=?', (nxt['id'],))
    if nxt['p1'] and nxt['p2'] and nxt['status'] == 'waiting':
        run("UPDATE tournament_matches SET status='ready' WHERE id=?", (nxt['id'],))


@bp.post('/tournaments/<int:tid>/start')
@need('tournaments', 'edit')
def tournament_start(tid):
    t = _tournament(tid)
    if t['status'] != 'open':
        raise ApiError('البطولة بدأت أو انتهت')
    players = qall('SELECT id FROM tournament_players WHERE tournament_id=? ORDER BY id', (tid,))
    n = len(players)
    if n < 2:
        raise ApiError('يلزم لاعبان على الأقل')
    ids = [p['id'] for p in players]
    random.SystemRandom().shuffle(ids)
    for seed, pid in enumerate(ids, 1):
        run('UPDATE tournament_players SET seed=? WHERE id=?', (seed, pid))
    seed_to_player = {i + 1: pid for i, pid in enumerate(ids)}
    size = 1 << max(1, math.ceil(math.log2(n)))
    rounds = int(math.log2(size))
    order = _seed_order(size)
    for r in range(1, rounds + 1):
        for pos in range(size >> r):
            p1 = p2 = None
            if r == 1:
                p1, p2 = seed_to_player.get(order[2 * pos]), seed_to_player.get(order[2 * pos + 1])
            run('INSERT INTO tournament_matches(tenant_id,tournament_id,round,pos,p1,p2,status) VALUES(?,?,?,?,?,?,?)',
                (T(), tid, r, pos, p1, p2, 'ready' if (p1 and p2) else 'waiting'))
    run("UPDATE tournaments SET status='running' WHERE id=?", (tid,))
    for m in qall('SELECT * FROM tournament_matches WHERE tournament_id=? AND round=1', (tid,)):   # byes advance automatically
        if bool(m['p1']) != bool(m['p2']):
            w = m['p1'] or m['p2']
            run("UPDATE tournament_matches SET status='bye',winner=? WHERE id=?", (w, m['id']))
            _advance(tid, m, w)
    audit('tournament_start', 'tournament', tid, new={'players': n, 'rounds': rounds})
    return jsonify({'ok': True, 'rounds': rounds})


@bp.post('/tournaments/<int:tid>/matches/<int:mid>/result')
@need('tournaments', 'edit')
def tournament_result(tid, mid):
    t = _tournament(tid)
    if t['status'] not in ('running', 'finished'):
        raise ApiError('البطولة لم تبدأ')
    m = own('tournament_matches', mid, 'المباراة', f'AND tournament_id={int(tid)}')
    if m['status'] not in ('ready', 'done') or not (m['p1'] and m['p2']):
        raise ApiError('المباراة غير جاهزة')
    d = body()
    s1, s2 = to_int(d.get('score1'), 'نتيجة اللاعب الأول', 0), to_int(d.get('score2'), 'نتيجة اللاعب الثاني', 0)
    if s1 == s2:
        raise ApiError('لا تُقبل نتيجة تعادل. حدّد فائزاً.')
    nxt = qone('SELECT * FROM tournament_matches WHERE tournament_id=? AND round=? AND pos=?', (tid, m['round'] + 1, m['pos'] // 2))
    if m['status'] == 'done' and nxt and nxt['status'] == 'done':
        raise ApiError('لا يمكن تعديل النتيجة بعد لعب المباراة التالية')
    winner = m['p1'] if s1 > s2 else m['p2']
    run("UPDATE tournament_matches SET score1=?,score2=?,winner=?,status='done' WHERE id=?", (s1, s2, winner, mid))
    if t['status'] == 'finished':
        run("UPDATE tournaments SET status='running',champion_id=NULL WHERE id=?", (tid,))
    _advance(tid, m, winner)
    audit('tournament_result', 'tournament', tid, new={'match': mid, 'score': [s1, s2]})
    return jsonify({'ok': True, 'finished': qone('SELECT status FROM tournaments WHERE id=?', (tid,))['status'] == 'finished'})


@bp.get('/public/tournaments')
def public_tournaments():
    t = _tenant_by_slug(request.args.get('lounge'))
    require_tenant_feature(t['id'], 'tournaments')
    rows = qall("SELECT id,name,game,starts_at,entry_fee,prize,max_players,status,(SELECT COUNT(*) FROM tournament_players p WHERE p.tournament_id=tournaments.id) players_count,"
                "(SELECT name FROM tournament_players p WHERE p.id=tournaments.champion_id) champion_name FROM tournaments WHERE tenant_id=? AND is_public=1 "
                "AND status!='cancelled' ORDER BY id DESC LIMIT 20", (t['id'],))
    return jsonify({'lounge': t['name'], 'tournaments': rows})


@bp.get('/public/tournaments/<int:tid>')
def public_tournament(tid):
    t = _tenant_by_slug(request.args.get('lounge'))
    require_tenant_feature(t['id'], 'tournaments')
    r = qone('SELECT * FROM tournaments WHERE id=? AND tenant_id=? AND is_public=1 AND status!=?', (tid, t['id'], 'cancelled'))
    if not r:
        raise ApiError('البطولة غير موجودة', 404)
    return jsonify(_t_view(r, public=True))


@bp.post('/public/tournaments/<int:tid>/register')
def public_tournament_register(tid):
    rate_limit('treg:' + client_ip(), 8, 3600)
    d = body()
    t = _tenant_by_slug(d.get('lounge'))
    require_tenant_feature(t['id'], 'tournaments')
    r = qone('SELECT * FROM tournaments WHERE id=? AND tenant_id=? AND is_public=1', (tid, t['id']))
    if not r or r['status'] != 'open':
        raise ApiError('التسجيل مغلق', 404)
    name, phone = clean(d.get('name'), 60), clean(d.get('phone'), 30)
    if len(name) < 2 or not wa_number(phone):
        raise ApiError('اكتب اسمك ورقم هاتف صحيح')
    if qone('SELECT COUNT(*) c FROM tournament_players WHERE tournament_id=?', (tid,))['c'] >= r['max_players']:
        raise ApiError('اكتمل عدد اللاعبين')
    if qone('SELECT 1 FROM tournament_players WHERE tournament_id=? AND phone=?', (tid, phone)):
        raise ApiError('هذا الرقم مسجّل مسبقاً')
    run('INSERT INTO tournament_players(tenant_id,tournament_id,name,phone,paid,source,created_at) VALUES(?,?,?,?,0,?,?)', (t['id'], tid, name, phone, 'online', now()))
    audit('tournament_register_online', 'tournament', tid, tenant_id=t['id'], user_id=None)
    return jsonify({'message': 'تم تسجيلك. سيتواصل معك الموظف لتأكيد الاشتراك ودفع الرسم.'})


# ================================================================ CRM segments + WhatsApp click-to-send
def _segment_sql(kind, days):
    lm = local_now()
    cut = iso(now_dt() - timedelta(days=days))
    if kind == 'birthday_today':
        return "AND birthday IS NOT NULL AND substr(birthday,-5)=?", [lm.strftime('%m-%d')]
    if kind == 'birthday_week':
        ds = [(lm + timedelta(days=i)).strftime('%m-%d') for i in range(7)]
        return f"AND birthday IS NOT NULL AND substr(birthday,-5) IN ({','.join('?' * 7)})", ds
    if kind == 'birthday_month':
        return "AND birthday IS NOT NULL AND substr(birthday,-5,2)=?", [lm.strftime('%m')]
    if kind == 'inactive':
        return "AND visits>0 AND last_visit IS NOT NULL AND last_visit<?", [cut]
    if kind == 'new':
        return "AND created_at>=?", [cut]
    if kind == 'frequent':
        return "AND visits>=?", [max(2, days)]
    if kind == 'vip':
        return "AND vip_tier!='عادي'", []
    if kind == 'all':
        return '', []
    raise ApiError('نوع الشريحة غير معروف')


@bp.get('/crm/summary')
@need('marketing', 'view')
def crm_summary():
    out = {}
    for key, kind, days in (('birthday_today', 'birthday_today', 0), ('birthday_week', 'birthday_week', 0), ('birthday_month', 'birthday_month', 0),
                            ('inactive_30', 'inactive', 30), ('inactive_60', 'inactive', 60), ('vip', 'vip', 0), ('frequent', 'frequent', 5), ('new_30', 'new', 30), ('all', 'all', 0)):
        sql, args = _segment_sql(kind, days)
        out[key] = qone(f'SELECT COUNT(*) c FROM customers WHERE tenant_id=? AND active=1 AND marketing_opt_out=0 {sql}', [T(), *args])['c']
    return jsonify({'segments': out})


@bp.get('/crm/segment')
@need('marketing', 'view')
def crm_segment():
    kind = request.args.get('kind', 'all')
    days = to_int(request.args.get('days', 30), 'الأيام', 1)
    sql, args = _segment_sql(kind, days)
    skip = to_int(request.args.get('skip_contacted_days', 0), 'الأيام', 0)
    if skip:
        sql += ' AND (last_contacted IS NULL OR last_contacted<?)'
        args.append(iso(now_dt() - timedelta(days=skip)))
    rows = qall('SELECT id,name,phone,birthday,visits,points,vip_tier,last_visit,last_contacted FROM customers '
                f'WHERE tenant_id=? AND active=1 AND marketing_opt_out=0 {sql} ORDER BY name LIMIT 300', [T(), *args])
    for r in rows:
        r['wa'] = wa_number(r['phone'])
        r['days_since'] = (now_dt() - parse(r['last_visit'])).days if r['last_visit'] else None
    tpl = {k: setting('wa_tpl_' + k) for k in ('birthday', 'winback', 'offer', 'tournament')}
    return jsonify({'customers': rows, 'templates': tpl, 'lounge': setting('business_name')})


@bp.post('/crm/contacted')
@need('marketing', 'create')
def crm_contacted():
    d = body()
    c = own('customers', d.get('customer_id'), 'العميل')
    kind = clean(d.get('kind'), 30) or 'manual'
    run('UPDATE customers SET last_contacted=? WHERE id=?', (now(), c['id']))
    audit('customer_contact', 'customer', c['id'], new={'channel': 'whatsapp', 'kind': kind})
    return jsonify({'ok': True})


# ================================================================ loyalty redemption
@bp.post('/orders/<int:oid>/redeem')
@need('checkout', 'create')
def order_redeem(oid):
    o = _order(oid, ('open',))
    if not o['customer_id']:
        raise ApiError('اربط الطلب بعميل أولاً')
    pts = to_int(body().get('points', 0), 'النقاط', 0)
    cust = qone('SELECT points FROM customers WHERE id=?', (o['customer_id'],))
    pv = max(1, to_int(setting('loyalty_point_value') or 50, 'قيمة النقطة', 1))
    recalc(oid)
    o = _order(oid)
    room = max(0, o['subtotal'] - o['discount'])
    if pts > cust['points']:
        raise ApiError(f'رصيد العميل {cust["points"]} نقطة فقط')
    if pts * pv > room:
        raise ApiError(f'أقصى استبدال لهذا الطلب {room // pv} نقطة')
    run('UPDATE orders SET points_used=?,points_discount=? WHERE id=?', (pts, pts * pv, oid))
    recalc(oid)
    audit('order_redeem', 'order', oid, new={'points': pts, 'value': pts * pv})
    return jsonify({'ok': True, 'discount': pts * pv})


# ================================================================ cash boxes
def _box_balance(bid, opening):
    r = qone("SELECT COALESCE(SUM(CASE WHEN kind IN ('deposit','transfer_in') THEN amount ELSE -amount END),0) s FROM cashbox_moves WHERE cashbox_id=?", (bid,))
    return opening + r['s']


@bp.get('/cashboxes')
@need('cashboxes', 'view')
def boxes_list():
    rows = qall('SELECT id,name,kind,opening FROM cashboxes WHERE tenant_id=? AND active=1 ORDER BY id', (T(),))
    for r in rows:
        r['balance'] = _box_balance(r['id'], r['opening'])
    return jsonify({'cashboxes': rows, 'total': sum(r['balance'] for r in rows)})


@bp.post('/cashboxes')
@need('cashboxes', 'create')
def boxes_create():
    d = body()
    name = clean(d.get('name'), 60)
    kind = d.get('kind', 'cash')
    if not name or kind not in ('cash', 'bank', 'wallet'):
        raise ApiError('الاسم والنوع مطلوبان')
    bid = run('INSERT INTO cashboxes(tenant_id,name,kind,opening,created_at) VALUES(?,?,?,?,?)',
              (T(), name, kind, to_int(d.get('opening', 0), 'الرصيد الافتتاحي', 0), now())).lastrowid
    audit('cashbox_create', 'cashbox', bid, new={'name': name})
    return jsonify({'id': bid})


def _move(bid, kind, amount, note, ref=None):
    run('INSERT INTO cashbox_moves(tenant_id,cashbox_id,kind,amount,note,ref,created_by,created_at) VALUES(?,?,?,?,?,?,?,?)',
        (T(), bid, kind, amount, note, ref, g.user['id'], now()))


@bp.post('/cashboxes/<int:bid>/move')
@need('cashboxes', 'create')
def box_move(bid):
    b = own('cashboxes', bid, 'الخزنة', 'AND active=1')
    d = body()
    kind = d.get('kind')
    if kind not in ('deposit', 'withdraw'):
        raise ApiError('نوع الحركة: إيداع أو سحب')
    amt = to_int(d.get('amount'), 'المبلغ', 1)
    note = clean(d.get('note'), 200)
    if not note:
        raise ApiError('اكتب سبب الحركة')
    if kind == 'withdraw' and amt > _box_balance(bid, b['opening']):
        raise ApiError('الرصيد لا يكفي')
    _move(bid, kind, amt, note)
    audit('cashbox_' + kind, 'cashbox', bid, new={'amount': amt, 'note': note})
    return jsonify({'ok': True})


@bp.post('/cashboxes/transfer')
@need('cashboxes', 'create')
def box_transfer():
    d = body()
    a = own('cashboxes', d.get('from_id'), 'الخزنة المصدر', 'AND active=1')
    b = own('cashboxes', d.get('to_id'), 'الخزنة الهدف', 'AND active=1')
    if a['id'] == b['id']:
        raise ApiError('اختر خزنتين مختلفتين')
    amt = to_int(d.get('amount'), 'المبلغ', 1)
    if amt > _box_balance(a['id'], a['opening']):
        raise ApiError('رصيد الخزنة المصدر لا يكفي')
    ref = f'T{now()}'
    note = clean(d.get('note'), 200) or 'تحويل بين الخزائن'
    _move(a['id'], 'transfer_out', amt, f'{note} → {b["name"]}', ref)
    _move(b['id'], 'transfer_in', amt, f'{note} ← {a["name"]}', ref)
    audit('cashbox_transfer', 'cashbox', a['id'], new={'to': b['id'], 'amount': amt})
    return jsonify({'ok': True})


@bp.get('/cashboxes/<int:bid>/statement')
@need('cashboxes', 'view')
def box_statement(bid):
    from .core import day_range
    b = own('cashboxes', bid, 'الخزنة')
    d1 = request.args.get('from') or (local_now() - timedelta(days=30)).strftime('%Y-%m-%d')
    d2 = request.args.get('to') or today_local()
    lo, hi = day_range(d1, d2)
    before = qone("SELECT COALESCE(SUM(CASE WHEN kind IN ('deposit','transfer_in') THEN amount ELSE -amount END),0) s FROM cashbox_moves WHERE cashbox_id=? AND created_at<?", (bid, lo))['s']
    bal = b['opening'] + before
    rows = qall('SELECT m.id,m.kind,m.amount,m.note,m.created_at,u.full_name by_user FROM cashbox_moves m LEFT JOIN users u ON u.id=m.created_by '
                'WHERE m.cashbox_id=? AND m.created_at>=? AND m.created_at<? ORDER BY m.id', (bid, lo, hi))
    for r in rows:
        bal += r['amount'] if r['kind'] in ('deposit', 'transfer_in') else -r['amount']
        r['balance'] = bal
    return jsonify({'cashbox': {**b, 'balance': _box_balance(bid, b['opening'])}, 'opening_for_range': b['opening'] + before, 'moves': rows})


# ================================================================ extra reports
def _rng():
    from .core import day_range
    d1 = request.args.get('from') or today_local()
    d2 = request.args.get('to') or d1
    return (d1, d2, *day_range(d1, d2))


@bp.get('/reports/devices')
@need('reports', 'view')
def rep_devices():
    require_feature('devices')
    from .ops import active_seconds
    _, _, a, b = _rng()
    out = {r['id']: {**r, 'sessions': 0, 'seconds': 0, 'revenue': 0} for r in
           qall('SELECT id,name,kind FROM devices WHERE tenant_id=? AND active=1 ORDER BY kind,name', (T(),))}
    for s in qall("SELECT * FROM game_sessions WHERE tenant_id=? AND status='ended' AND started_at>=? AND started_at<? LIMIT 20000", (T(), a, b)):
        r = out.get(s['device_id'])
        if r:
            r['sessions'] += 1
            r['seconds'] += active_seconds(s)
            r['revenue'] += s['price'] or 0
    rows = sorted(out.values(), key=lambda r: -r['revenue'])
    for r in rows:
        r['hours'] = round(r['seconds'] / 3600, 1)
        r['avg_per_hour'] = int(r['revenue'] / (r['seconds'] / 3600)) if r['seconds'] else 0
    return jsonify({'devices': rows})


@bp.get('/reports/staff')
@need('reports', 'view')
def rep_staff():
    require_feature('employees')
    _, _, a, b = _rng()
    rows = qall("SELECT u.id,u.full_name,COUNT(o.id) orders,COALESCE(SUM(o.total),0) sales,COALESCE(SUM(o.discount+o.points_discount),0) discounts "
                "FROM orders o JOIN users u ON u.id=o.user_id WHERE o.tenant_id=? AND o.status IN ('completed','refunded') AND o.completed_at>=? AND o.completed_at<? "
                "GROUP BY u.id ORDER BY sales DESC", (T(), a, b))
    canc = {r['user_id']: r['c'] for r in qall("SELECT user_id,COUNT(*) c FROM orders WHERE tenant_id=? AND status='cancelled' AND created_at>=? AND created_at<? GROUP BY user_id", (T(), a, b))}
    for r in rows:
        r['cancelled'] = canc.get(r['id'], 0)
        r['avg_invoice'] = int(r['sales'] / r['orders']) if r['orders'] else 0
    return jsonify({'staff': rows})


@bp.get('/reports/departments')
@need('reports', 'view')
def rep_departments():
    require_feature('pos')
    _, _, a, b = _rng()
    rows = qall("SELECT i.department,SUM(i.qty*i.price) sales,SUM(i.qty*i.cost) cost FROM order_items i JOIN orders o ON o.id=i.order_id "
                "WHERE o.tenant_id=? AND o.status IN ('completed','refunded') AND o.completed_at>=? AND o.completed_at<? GROUP BY i.department", (T(), a, b))
    for r in rows:
        r['sales'], r['cost'] = int(round(r['sales'])), int(round(r['cost']))
        r['profit'] = r['sales'] - r['cost']
        r['label'] = DEPTS.get(r['department'], r['department'])
    return jsonify({'departments': rows, 'note': 'المبالغ قبل الخصومات على مستوى الفاتورة'})


# ================================================================ CSV import (data migration)
ALIASES = {
    'name': ('name', 'الاسم', 'اسم العميل', 'اسم المنتج', 'اسم المادة'),
    'phone': ('phone', 'الهاتف', 'رقم الهاتف', 'الموبايل', 'رقم الموبايل'),
    'birthday': ('birthday', 'تاريخ الميلاد', 'الميلاد'),
    'notes': ('notes', 'ملاحظات'),
    'price': ('price', 'السعر', 'سعر البيع'),
    'cost': ('cost', 'التكلفة', 'الكلفة', 'سعر الشراء'),
    'category': ('category', 'التصنيف', 'الفئة', 'القسم'),
    'department': ('department', 'dept', 'قسم الطباعة'),
    'unit': ('unit', 'الوحدة'),
    'min_stock': ('min_stock', 'الحد الأدنى'),
}
IMPORTS = {'customers': ('customers', ('name', 'phone', 'birthday', 'notes')), 'products': ('products', ('name', 'price', 'cost', 'category', 'department')),
           'items': ('inventory', ('name', 'unit', 'min_stock'))}


def _csv_rows(text):
    text = (text or '').lstrip('﻿')
    if not text.strip():
        raise ApiError('الملف فارغ')
    first = text.splitlines()[0]
    delim = max(',;\t', key=first.count)
    rd = csv.reader(io.StringIO(text), delimiter=delim)
    head = [h.strip().lower() for h in next(rd)]
    return head, [r for r in rd if any(c.strip() for c in r)]


@bp.post('/import/<kind>')
def import_csv(kind):
    if not g.get('user'):
        raise ApiError('يجب تسجيل الدخول', 401)
    if kind not in IMPORTS:
        raise ApiError('نوع الاستيراد غير معروف', 404)
    module, cols = IMPORTS[kind]
    if not has(module, 'create') or not has('imports', 'create'):
        raise ApiError('لا تملك صلاحية الاستيراد', 403)
    d = body()
    text = d.get('csv') or ''
    if len(text) > 400_000:
        raise ApiError('الملف كبير. قسّمه إلى ملفات أصغر (حتى 1000 سطر).')
    head, rows = _csv_rows(text)
    if len(rows) > 1000:
        raise ApiError('الحد الأقصى 1000 سطر في المرة الواحدة')
    idx = {}
    for c in cols:
        for i, h in enumerate(head):
            if h in ALIASES[c]:
                idx.setdefault(c, i)
    if 'name' not in idx:
        raise ApiError('لم أجد عمود الاسم. الأعمدة المتاحة: ' + ', '.join(head))
    dry = bool(d.get('dry_run'))
    table = {'customers': 'customers', 'products': 'products', 'items': 'inventory_items'}[kind]
    seen = {r['n'] for r in qall(f'SELECT lower(name) n FROM {table} WHERE tenant_id=? AND active=1', (T(),))}
    created, skipped, errors, sample = 0, 0, [], []
    dept_by_label = {v: k for k, v in DEPTS.items()}
    for ln, r in enumerate(rows, 2):
        def col(c):
            return r[idx[c]].strip() if c in idx and idx[c] < len(r) else ''
        name = clean(col('name'), 120)
        if not name:
            errors.append({'line': ln, 'error': 'الاسم فارغ'})
            continue
        if name.lower() in seen:
            skipped += 1
            continue
        try:
            if kind == 'customers':
                vals = (name, clean(col('phone'), 30), norm_birthday(col('birthday')), clean(col('notes'), 300))
            elif kind == 'products':
                dept = col('department')
                dept = dept if dept in DEPTS else dept_by_label.get(dept, 'mini_bar')
                vals = (name, to_int(col('price') or 0, 'السعر', 0), to_int(col('cost') or 0, 'التكلفة', 0), clean(col('category'), 60), dept)
            else:
                vals = (name, clean(col('unit'), 20) or 'قطعة', float(col('min_stock') or 0))
        except (ApiError, ValueError) as e:
            errors.append({'line': ln, 'error': getattr(e, "msg", None) or str(e)})
            continue
        seen.add(name.lower())
        created += 1
        if len(sample) < 5:
            sample.append(list(vals))
        if dry:
            continue
        if kind == 'customers':
            run('INSERT INTO customers(tenant_id,name,phone,birthday,notes,created_by,created_at) VALUES(?,?,?,?,?,?,?)', (T(), vals[0], vals[1], vals[2], vals[3], g.user['id'], now()))
        elif kind == 'products':
            cat_id = None
            if vals[3]:
                c = qone('SELECT id FROM categories WHERE tenant_id=? AND lower(name)=? AND active=1', (T(), vals[3].lower()))
                cat_id = c['id'] if c else run('INSERT INTO categories(tenant_id,name,department) VALUES(?,?,?)', (T(), vals[3], vals[4])).lastrowid
            run('INSERT INTO products(tenant_id,category_id,name,price,cost,department) VALUES(?,?,?,?,?,?)', (T(), cat_id, vals[0], vals[1], vals[2], vals[4]))
        else:
            run('INSERT INTO inventory_items(tenant_id,name,unit,min_stock) VALUES(?,?,?,?)', (T(), vals[0], vals[1], vals[2]))
    if not dry:
        audit('import_' + kind, kind, None, new={'created': created, 'skipped': skipped, 'errors': len(errors)})
    return jsonify({'created': created, 'skipped': skipped, 'errors': errors[:50], 'sample': sample, 'dry_run': dry})
