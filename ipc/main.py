# SPDX-License-Identifier: GPL-3.0-or-later

"""AI Router for KiCad 11 and later, which start plugins as programs of
their own and have no pcbnew module. KiCad runs this file; it asks KiCad
which board is open and shows the same window as in KiCad 10."""
import os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path: sys.path.insert(0, HERE)
os.environ['AIR_IPC'] = '1'   # ai_router/__init__.py: no pcbnew plugin to register


def ask_kicad():
    """(path of the open board or '', path of KiCad's own kicad-cli or None)"""
    import kipy
    from kipy.errors import ApiError
    k = kipy.KiCad(timeout_ms=10000)
    try: cli = k.get_kicad_binary_path('kicad-cli') or None
    except ApiError: cli = None
    try: doc = k.get_board().document
    except ApiError: return '', cli   # no board open: the window asks for one
    name = doc.board_filename
    return (os.path.join(doc.project.path, name) if name else ''), cli


def main():
    try:
        import wx
    except ImportError as e:
        sys.exit('AI Router needs wxPython (%s). On Debian and Ubuntu: sudo apt install python3-wxgtk4.0, then restart KiCad.' % e)
    app = wx.App(False)
    try:
        path, cli = ask_kicad()
    except Exception as e:
        wx.MessageBox('KiCad did not answer: %s\n\nIs the API server on? Preferences > Plugins > Enable KiCad API.' % e, 'AI Router', wx.OK | wx.ICON_ERROR)
        return 1
    from ai_router import kicad_tools
    kicad_tools.RUNNING_CLI = cli if cli and os.path.isfile(cli) else None
    from ai_router.dialog import RouterDialog
    dlg = RouterDialog(None, path)
    dlg.Raise(); dlg.ShowModal(); dlg.Destroy()
    return 0


if __name__ == '__main__': sys.exit(main())
