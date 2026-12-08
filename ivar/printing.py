"""Direct delivery of kitchen / mini-bar / hookah tickets to network thermal printers (raw ESC/POS over TCP, port 9100).

What this module does and does NOT do
- It draws the ticket as a bitmap (Arabic is shaped and ordered here, so it never depends on the printer's own Arabic
  code page) and sends it to ``ip:port`` of a LAN / Wi-Fi printer.
- Raw port 9100 has no reply channel: "sent" means the printer's network port accepted the bytes. Out-of-paper or a
  jammed cutter cannot be detected from here.
- The server must be able to open a TCP connection to the printer, i.e. it has to run on the same network as the
  printer (a PC inside the lounge). A cloud server or Codespace cannot reach 192.168.x.x, and then the job is marked
  *failed* with the reason, never silently "printed".
- Only private-network addresses are accepted, so this feature cannot be used to make the server call the internet.
"""
import ipaddress
import os
import re
import socket
import time
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
FONT_BOLD = os.path.join(HERE, 'fonts', 'DejaVuSans-Bold.ttf')   # bundled (Bitstream Vera licence, see fonts/DEJAVU-LICENSE.txt)
DEPT_NAMES = {'mini_bar': 'المشروبات والحلويات', 'hookah': 'الأركيلة', 'cashier': 'الكاشير'}
DOTS = {'58': 384, '80': 576}     # printable width in dots at 203 dpi
CONNECT_TIMEOUT = 3.0


class PrintError(Exception):
    """A printing problem that can be shown to the user as is (Arabic text, no secrets)."""


# ---------------------------------------------------------------- Arabic shaping + visual order
_FORMS = {}    # base letter -> {'isolated'|'final'|'initial'|'medial': presentation form}
_LIGA = {}     # alef variant -> {'isolated'|'final': lam-alef ligature}


def _build_tables():
    for cp in list(range(0xFB50, 0xFC00)) + list(range(0xFE70, 0xFF00)):
        ch = chr(cp)
        dec = unicodedata.decomposition(ch)
        if not dec.startswith('<'):
            continue
        tag, _, rest = dec[1:].partition('> ')
        if tag not in ('isolated', 'final', 'initial', 'medial'):
            continue
        parts = rest.split()
        if len(parts) == 1:
            _FORMS.setdefault(chr(int(parts[0], 16)), {})[tag] = ch
        elif len(parts) == 2 and parts[0] == '0644':
            _LIGA.setdefault(chr(int(parts[1], 16)), {})[tag] = ch


_build_tables()
_STRIP = set('ًٌٍَُِّْٰٕٓٔـ‌‍‎‏')


def shape(text):
    """Logical Arabic -> contextual presentation forms (still in logical order)."""
    s = [c for c in str(text) if c not in _STRIP]
    out, i, n, prev_joins = [], 0, len(s), False
    while i < n:
        c = s[i]
        f = _FORMS.get(c)
        if not f:
            out.append(c)
            prev_joins = False
            i += 1
            continue
        if c == 'ل' and i + 1 < n and s[i + 1] in _LIGA:
            lig = _LIGA[s[i + 1]]
            out.append(lig['final'] if prev_joins and 'final' in lig else lig['isolated'])
            prev_joins = False
            i += 2
            continue
        nxt = _FORMS.get(s[i + 1]) if i + 1 < n else None
        dual = 'initial' in f
        joins_next = dual and nxt is not None and 'final' in nxt
        joins_prev = prev_joins and 'final' in f
        form = 'medial' if (joins_prev and joins_next) else 'final' if joins_prev else 'initial' if joins_next else 'isolated'
        out.append(f.get(form) or f.get('isolated') or c)
        prev_joins = dual
        i += 1
    return ''.join(out)


_LTR = re.compile(r'[A-Za-z0-9٠-٩%]+(?:[ .,:/\-+][A-Za-z0-9٠-٩%]+)*')
_MIRROR = str.maketrans('()[]{}<>«»', ')(][}{><»«')


def visual(logical):
    """Right-to-left line -> the characters in left-to-right drawing order (numbers and Latin words keep their order)."""
    segs, pos = [], 0
    for m in _LTR.finditer(logical):
        if m.start() > pos:
            segs.append((False, logical[pos:m.start()]))
        segs.append((True, m.group()))
        pos = m.end()
    if pos < len(logical):
        segs.append((False, logical[pos:]))
    return ''.join(t if ltr else t[::-1].translate(_MIRROR) for ltr, t in reversed(segs))


def _disp(text):
    return visual(shape(text))


# ---------------------------------------------------------------- drawing the ticket
def _fonts():
    try:
        from PIL import ImageFont
    except ImportError:
        raise PrintError('مكتبة Pillow غير مثبّتة على السيرفر (الأمر: pip install -r requirements.txt) ثم أعد تشغيل السيرفر')
    if not os.path.isfile(FONT_BOLD):
        raise PrintError('ملف الخط ivar/fonts/DejaVuSans-Bold.ttf ناقص من النسخة')
    mk = lambda size: ImageFont.truetype(FONT_BOLD, size, layout_engine=ImageFont.Layout.BASIC)   # BASIC: we already did shaping + ordering
    return {'big': mk(46), 'mid': mk(34), 'item': mk(32), 'small': mk(24)}


def _qty(q):
    try:
        q = float(q)
    except (TypeError, ValueError):
        return str(q)
    return str(int(q)) if q == int(q) else ('%g' % q)


def render_ticket(t, paper='80'):
    """t = {'department','table','order','time','by','business','items':[{name,qty,note}], 'title'?}. Returns a PIL image (mode L)."""
    from PIL import Image, ImageDraw
    F = _fonts()
    W = DOTS.get(str(paper), 576)
    M = 10
    probe = ImageDraw.Draw(Image.new('L', (W, 10), 255))
    width = lambda txt, f: probe.textlength(_disp(txt), font=f)

    def wrap(txt, f, maxw):
        lines, cur = [], ''
        for w in str(txt).split():
            trial = (cur + ' ' + w).strip()
            if cur and width(trial, f) > maxw:
                lines.append(cur)
                cur = w
            else:
                cur = trial
        if cur:
            lines.append(cur)
        return lines or ['']

    ops, y = [], 8                                   # (kind, y, payload...)
    dept = t.get('title') or DEPT_NAMES.get(t.get('department'), t.get('department') or '')
    ops.append(('bar', y, dept, F['mid']))
    y += 58
    if t.get('table'):
        ops.append(('center', y, str(t['table']), F['big']))
        y += 62
    meta = []
    if t.get('order') not in (None, ''):
        meta.append(f"طلب {t['order']}")
    if t.get('time'):
        meta.append(str(t['time']))
    if meta:
        ops.append(('center', y, '   '.join(meta), F['small']))
        y += 32
    if t.get('by'):
        ops.append(('center', y, f"الموظف: {t['by']}", F['small']))
        y += 32
    ops.append(('dash', y + 4))
    y += 18
    total = 0
    qw = max([76] + [int(width(_qty(i.get('qty')) + '×', F['mid'])) + 18 for i in t.get('items') or []])    # room for the quantity column
    for it in t.get('items') or []:
        total += float(it.get('qty') or 0)
        ops.append(('qty', y, _qty(it.get('qty')) + '×', F['mid']))
        for ln in wrap(it.get('name', ''), F['item'], W - 2 * M - qw):
            ops.append(('name', y, ln, F['item'], qw))
            y += 42
        if it.get('note'):
            for ln in wrap('» ' + str(it['note']), F['small'], W - 2 * M - qw):
                ops.append(('name', y, ln, F['small'], qw))
                y += 30
        y += 8
    ops.append(('dash', y))
    y += 14
    if t.get('items'):
        ops.append(('center', y, f"عدد الأصناف: {_qty(total)}", F['small']))
        y += 32
    if t.get('business'):
        ops.append(('center', y, str(t['business']), F['small']))
        y += 32
    for extra in t.get('footer') or []:
        ops.append(('center', y, extra, F['small']))
        y += 30
    y += 14

    img = Image.new('L', (W, y), 255)
    d = ImageDraw.Draw(img)
    for op in ops:
        kind = op[0]
        if kind == 'dash':
            for x in range(M, W - M, 14):
                d.line([(x, op[1]), (x + 7, op[1])], fill=0, width=2)
        elif kind == 'bar':
            d.rectangle([M, op[1], W - M, op[1] + 50], fill=0)
            txt = _disp(op[2])
            d.text(((W - d.textlength(txt, font=op[3])) / 2, op[1] + 4), txt, font=op[3], fill=255)
        elif kind == 'center':
            txt = _disp(op[2])
            d.text(((W - d.textlength(txt, font=op[3])) / 2, op[1]), txt, font=op[3], fill=0)
        elif kind == 'qty':
            txt = _disp(op[2])
            d.text((W - M - d.textlength(txt, font=op[3]), op[1] + 2), txt, font=op[3], fill=0)
        elif kind == 'name':
            txt = _disp(op[2])
            d.text((W - M - op[4] - d.textlength(txt, font=op[3]), op[1]), txt, font=op[3], fill=0)
    return img


# ---------------------------------------------------------------- ESC/POS
def escpos_raster(img, band=128):
    """PIL image -> ESC/POS bytes: init, bitmap in bands (GS v 0), feed, partial cut."""
    from PIL import ImageOps
    bw = ImageOps.invert(img.convert('L')).point(lambda p: 255 if p > 127 else 0).convert('1')   # ink = 1
    w, h = bw.size
    if w % 8:
        raise PrintError('عرض الصورة لازم يقبل القسمة على 8')
    rb = w // 8
    raw = bw.tobytes()
    out = bytearray(b'\x1b@')
    for top in range(0, h, band):
        rows = min(band, h - top)
        out += b'\x1d\x76\x30\x00' + bytes([rb & 255, rb >> 8, rows & 255, rows >> 8]) + raw[top * rb:(top + rows) * rb]
    out += b'\n\n\n\x1d\x56\x42\x00'
    return bytes(out)


def ticket_bytes(t, paper='80'):
    return escpos_raster(render_ticket(t, paper))


# ---------------------------------------------------------------- the network part
def check_target(ip, port, allow_loopback=False):
    """Only a literal private-network address is accepted (no host names, no internet, no loopback/link-local)."""
    try:
        a = ipaddress.ip_address(str(ip or '').strip())
    except ValueError:
        raise PrintError('عنوان IP للطابعة ناقص أو غير صحيح. اكتب أرقاماً مثل 192.168.1.50 بصفحة الطابعات')
    if a.is_loopback and allow_loopback:
        pass
    elif a.is_loopback or a.is_link_local or a.is_unspecified or a.is_multicast or not a.is_private:
        raise PrintError('عنوان الطابعة لازم يكون من شبكة الصالة الداخلية (192.168.x.x أو 10.x.x.x أو 172.16-31.x.x)')
    try:
        port = int(port or 9100)
    except (TypeError, ValueError):
        raise PrintError('منفذ الطابعة غير صحيح (غالباً 9100)')
    if not 1 <= port <= 65535:
        raise PrintError('منفذ الطابعة غير صحيح (غالباً 9100)')
    return str(a), port


def send_raw(ip, port, data, timeout=CONNECT_TIMEOUT):
    try:
        with socket.create_connection((ip, port), timeout=timeout) as s:
            s.settimeout(8)
            s.sendall(data)
            try:
                s.shutdown(socket.SHUT_WR)
            except OSError:
                pass
            time.sleep(0.25)                          # let the printer swallow the last bytes before the socket closes
    except socket.timeout:
        raise PrintError(f'الطابعة {ip}:{port} ما ردّت. تأكد أنها شغّالة وأن السيرفر على نفس شبكتها (السيرفر السحابي/الـCodespace ما يوصل لشبكة الصالة)')
    except OSError as e:
        raise PrintError(f'تعذّر الاتصال بالطابعة {ip}:{port} ({e.strerror or type(e).__name__}). تأكد من العنوان والمنفذ ومن أن السيرفر على نفس شبكتها')


def print_ticket(printer, t, allow_loopback=False):
    """Draw + send. `printer` is a printers row (ip, port, paper). Raises PrintError."""
    ip, port = check_target(printer.get('ip'), printer.get('port'), allow_loopback)
    data = ticket_bytes(t, printer.get('paper') or '80')
    send_raw(ip, port, data)
    return f'{ip}:{port}'
