"""Ticket drawing (Arabic shaping + bitmap) and raw delivery to a network printer, against a fake printer on a local TCP port."""
import socket
import threading

import pytest

pytest.importorskip('PIL')
from ivar import printing as P  # noqa: E402

TICKET = {'department': 'mini_bar', 'table': 'طاولة 5', 'order': 'ORD-0123', 'time': '14:35', 'by': 'سجاد', 'business': 'GAME ZONE',
          'items': [{'name': 'ماء', 'qty': 2}, {'name': 'عصير برتقال طبيعي كبير مع ثلج وبدون سكر', 'qty': 1, 'note': 'بدون ثلج'},
                    {'name': 'بيبسي 330ml', 'qty': 3}, {'name': 'شاي', 'qty': 1.5}]}


def test_arabic_is_joined_and_ordered_for_a_left_to_right_bitmap():
    assert P.shape('لا') == 'ﻻ'                                   # lam-alef ligature
    assert P.shape('بيت') == 'ﺑﻴﺖ'                      # initial, medial, final forms
    assert P.shape('بسم') == '\ufe91\ufeb4\ufee2'                      # beh initial, seen medial, meem final
    assert P.shape('داب') == '\ufea9\ufe8d\ufe8f'                      # dal / alef never join the next letter: all isolated
    v = P.visual(P.shape('بيبسي 330ml'))
    assert v.startswith('330ml ')                                      # numbers / Latin keep their own order inside the right-to-left line
    assert P.visual('(أ)') == '(أ)'[::-1].translate(P._MIRROR)         # brackets mirror


@pytest.mark.parametrize('paper,width', [('80', 576), ('58', 384)])
def test_ticket_bytes_are_a_valid_escpos_bitmap(paper, width):
    img = P.render_ticket(TICKET, paper)
    assert img.size[0] == width and img.size[1] > 150
    assert img.getextrema() == (0, 255)                                   # ink and paper both present
    data = P.ticket_bytes(TICKET, paper)
    assert data.startswith(b'\x1b@') and data.endswith(b'\x1d\x56\x42\x00')
    i, rows_total = 2, 0
    rb = width // 8
    while data[i:i + 4] == b'\x1d\x76\x30\x00':                          # every band: header + exactly rb*rows bytes
        xl, xh, yl, yh = data[i + 4:i + 8]
        assert xl + 256 * xh == rb
        rows = yl + 256 * yh
        i += 8 + rb * rows
        rows_total += rows
    assert rows_total == img.size[1] and data[i:] == b'\n\n\n\x1d\x56\x42\x00'


def test_only_private_network_addresses_are_accepted():
    assert P.check_target('192.168.1.50', 9100) == ('192.168.1.50', 9100)
    assert P.check_target('10.0.0.7', None) == ('10.0.0.7', 9100)
    for bad in ('8.8.8.8', 'printer.local', '', None, '169.254.169.254', '0.0.0.0', '127.0.0.1', '224.0.0.1', 'http://192.168.1.5'):
        with pytest.raises(P.PrintError):
            P.check_target(bad, 9100)
    assert P.check_target('127.0.0.1', 9100, allow_loopback=True)[0] == '127.0.0.1'
    for port in (-1, 70000, 'x'):
        with pytest.raises(P.PrintError):
            P.check_target('192.168.1.5', port)


def _fake_printer():
    srv = socket.socket()
    srv.bind(('127.0.0.1', 0))
    srv.listen(1)
    got = []

    def serve():
        c, _ = srv.accept()
        buf = b''
        while True:
            chunk = c.recv(65536)
            if not chunk:
                break
            buf += chunk
        got.append(buf)
        c.close()
        srv.close()
    t = threading.Thread(target=serve, daemon=True)
    t.start()
    return srv.getsockname()[1], got, t


def test_ticket_reaches_a_network_printer_byte_for_byte():
    port, got, t = _fake_printer()
    where = P.print_ticket({'ip': '127.0.0.1', 'port': port, 'paper': '80'}, TICKET, allow_loopback=True)
    t.join(5)
    assert where == f'127.0.0.1:{port}' and got and got[0] == P.ticket_bytes(TICKET, '80')


def test_unreachable_printer_is_reported_not_hidden():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()                                                            # nothing listens here any more
    with pytest.raises(P.PrintError) as e:
        P.print_ticket({'ip': '127.0.0.1', 'port': port}, TICKET, allow_loopback=True)
    assert 'تعذّر' in str(e.value)
