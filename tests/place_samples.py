# SPDX-License-Identifier: GPL-3.0-or-later
"""A small board and a stand-in placer for the placement tests."""


def fp(ref, value, x, y, pads, lib='L:P', sheet='', locked=False, rot=0, yard=True):
    """pads: [(number, net, function, dx, dy)]; `yard`: with a courtyard."""
    X, Y = [p[3] for p in pads], [p[4] for p in pads]
    return ('(footprint "%s" (layer "F.Cu") %s(at %g %g%s) (property "Reference" "%s" (at 0 0)) (property "Value" "%s" (at 0 0)) (sheetname "%s")\n' % (lib, '(locked yes) ' if locked else '', x, y, ' %g' % rot if rot else '', ref, value, sheet or '/')
            + '\n'.join('(pad "%s" smd rect (at %g %g) (size 0.6 0.6) (layers "F.Cu") (net "%s") (pinfunction "%s"))' % (n, dx, dy, net, fn) for n, net, fn, dx, dy in pads) + ('\n(fp_rect (start %g %g) (end %g %g) (stroke (width 0.05) (type solid)) (layer "F.CrtYd"))' % (min(X) - .55, min(Y) - .55, max(X) + .55, max(Y) + .55) if yard else '') + ')\n')


def two(ref, value, x, y, a, b, **k): return fp(ref, value, x, y, [('1', a, '', -.8, 0), ('2', b, '', .8, 0)], **k)


def board(*parts, extra=''):
    return ('(kicad_pcb (version 20260206) (generator "t") (layers (0 "F.Cu" signal) (2 "B.Cu" signal) (25 "Edge.Cuts" user))\n'
            '(gr_rect (start 0 0) (end 80 60) (layer "Edge.Cuts"))\n' + ''.join(parts) + extra + ')\n')


MCU = fp('U1', 'STM32', 20, 20, [('1', '+3V3', 'VDD', -3, -2), ('2', '+3V3', 'VDD', 3, 2), ('3', 'GND', 'VSS', 3, -2), ('4', 'XI', 'OSC_IN', -3, 0), ('5', 'XO', 'OSC_OUT', -3, 1), ('6', 'SIG', 'PA0', 3, 0)])
BUCK = fp('U2', 'TPS5430', 50, 20, [('1', '+12V', 'VIN', -2, -1), ('2', 'SW', 'SW', 2, -1), ('3', 'FB', 'FB', 2, 1), ('4', 'GND', 'GND', -2, 1), ('5', 'BST', 'BOOT', 0, 1)])
FULL = board(MCU, BUCK, two('C1', '100nF', 22, 24, '+3V3', 'GND'), two('C2', '100nF', 40, 50, '+3V3', 'GND'),
             fp('Y1', '8MHz', 12, 20, [('1', 'XI', '', -1, 0), ('2', 'XO', '', 1, 0)], lib='Crystal:C'), two('C3', '18pF', 10, 18, 'XI', 'GND'), two('C4', '18pF', 10, 22, 'XO', 'GND'),
             two('L1', '10uH', 55, 20, 'SW', '+5V'), two('C5', '10uF', 45, 20, '+12V', 'GND'), two('C6', '22uF', 60, 20, '+5V', 'GND'), two('C7', '100nF', 50, 25, 'BST', 'SW'),
             two('R1', '10k', 52, 24, '+5V', 'FB'), two('R2', '3k3', 54, 24, 'FB', 'GND'),
             extra='(segment (start 1 1) (end 2 2) (width 0.2) (layer "F.Cu") (net "SIG"))\n(via (at 3 3) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (net "GND"))\n(via (at 4 4) (size 0.6) (drill 0.3) (layers "F.Cu" "B.Cu") (locked yes) (net "GND"))\n')

# moves C2 to a spot that depends on the seed; seed 9 finds no room
PLACER = '''#!/usr/bin/env python3
import json, sys
a = sys.argv[1:]
if '--help' in a: print('--constraints TEXT:FILE'); sys.exit(0)
g = lambda k: a[a.index(k) + 1]
c = json.load(open(g('--constraints'), encoding='utf-8')); seed = int(g('--seed'))
t = open(a[0], encoding='utf-8').read()
if seed == 9: sys.exit('no room')
if 'C2' not in c['fixed']: t = t.replace('(at 40 50) (property "Reference" "C2"', '(at 2%d 26) (property "Reference" "C2"' % seed)
open(g('-o'), 'w', encoding='utf-8').write(t)
json.dump({'placement': [{'ref': 'C2', 'movable': 'C2' not in c['fixed']}, {'ref': 'U1', 'movable': False}]}, open(g('--json'), 'w'))
'''
