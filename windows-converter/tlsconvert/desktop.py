#!/usr/bin/env python3
"""
A real application window, not a browser tab.

⭐ THE RENDERER STAYS WebGL, AND THAT IS THE POINT. Millions of points need a
GPU, and on a bare Windows machine with nothing installed the only GPU renderer
available is the browser's. What the operator actually objected to was the
*browser*: a tab, an address bar, a URL to copy. So the page is hosted inside a
native window through WebView2 -- which ships with Windows 11 as part of Edge --
and the proven 59-million-point path underneath is untouched.

The alternative, a native OpenGL viewer via PyOpenGL or moderngl, means
rewriting the renderer and bundling GL loaders, and buys nothing the operator
can see. It also reintroduces exactly the driver-dependent failure this project
already hit once: a black window with nothing reported.

⛔ THE WINDOW MUST BE OPENED FROM THE MAIN THREAD. Both WebView2 and tkinter
want the thread they were created on, and a window created inside the HTTP
handler thread hangs the server instead of failing cleanly.
"""

import os
import sys
import webbrowser


def silence_missing_console():
    """
    ⛔ A --windowed PyInstaller APP HAS NO stdout, AND IT IS None, NOT A SINK.

    So the first `print()` raises AttributeError and the program dies before its
    window ever appears -- which is exactly what happened: the console twin ran
    perfectly while the windowed build showed "Unhandled exception in script",
    and the only difference between them was the flag. This is the same shape as
    the ASCII bug already on the record twice here: console output killing a
    program that has no console.

    Call this FIRST, before anything prints. Returns True if it patched.
    """
    patched = False
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w")
        patched = True
    if sys.stderr is None:
        sys.stderr = sys.stdout
        patched = True
    return patched


def have_native():
    """Can a native window actually be shown here?"""
    try:
        import webview                                   # noqa: F401
    except Exception:
        return False
    return True


def native_backend():
    """
    Load the window backend `webview.start()` would load, without a window.

    Returns `(True, renderer)` or `(False, why)`.

    ⛔⛔ `have_native` CANNOT SEE THE FAILURE THE SELFTEST EXISTS FOR.
    `import webview` loads none of the backend: pywebview picks one and
    imports it (pythonnet's `clr`, WinForms, the Edge control) only inside
    `webview.start()`. Measured in the venv: with `clr` blocked, `import
    webview` still succeeds, so a bundle missing the backend reported
    "native window backend available: True" and then fell back to the
    browser at the first real start (the 45th pass's sweep,
    `tlspie_studio.py:242`). This runs pywebview's own loader, the one
    `start()` calls, and so fails exactly where a real start would.
    ⚠ It sets up the backend's application object, so it is for the
    selftest, not for the ordinary start path.
    """
    try:
        import importlib
        # ⛔ NOT `from webview import guilib`: the package binds a module
        # attribute `guilib = None`, which that form returns instead of the
        # submodule.
        lib = importlib.import_module("webview.guilib").initialize()
    except Exception as exc:                             # noqa: BLE001
        return False, "%s: %s" % (type(exc).__name__, exc)
    return True, str(getattr(lib, "renderer", None) or lib.__name__)


def choose_captures(title="Choose captures to open"):
    """
    Native file picker, so the exe can be launched with no arguments.

    Returns [] if the operator cancels, which is a normal outcome and not an
    error -- the caller should exit quietly rather than complain.
    """
    try:
        import tkinter
        from tkinter import filedialog
    except Exception:
        return []
    root = tkinter.Tk()
    root.withdraw()
    try:
        paths = filedialog.askopenfilenames(
            title=title,
            filetypes=[("Scanner captures", "*.pcap"),
                       ("Point clouds", "*.las *.laz *.ply"),
                       ("All files", "*.*")])
        return list(paths or [])
    finally:
        root.destroy()


# The live native window, so a request arriving on a server thread can ask it to
# open a file dialog. pywebview marshals create_file_dialog onto its own GUI
# thread, which is the only way to get a native picker out of a page: the server
# thread cannot make one itself without hanging.
WINDOW = [None]


# ⛔⛔ NO PUNCTUATION IN A FILTER DESCRIPTION. pywebview validates every one of
# these against `^([\w ]+)\((\*(?:\.(?:\w+|\*))*...)\)$` before it opens
# anything -- word characters and spaces only -- so the perfectly ordinary
# "TLS-Pie project (*.tlspie)" raised ValueError on the HYPHEN, and Save project
# did nothing at all. The captures filter had no hyphen in it, which is why
# Browse went on working and made the fault look like it belonged to projects.
# These are checked against pywebview's own parser by the test suite, because a
# rule this arbitrary will not be remembered.
CAPTURE_FILTERS = ("Scans and clouds (*.pcap;*.las;*.laz;*.ply)",
                   "Scanner captures (*.pcap)",
                   "Point clouds (*.las;*.laz;*.ply)",
                   "All files (*.*)")
# ⛔ PLAIN WORDS AND SPACES IN EVERY LABEL. pywebview validates each
# filter against ^([\\w ]+)\\(...\\)$ before it opens anything, so a
# hyphen or a comma here raises instead of showing a dialog -- which is
# exactly how "TLS-Pie project (*.tlspie)" once made Save do nothing.
IMAGE_FILTERS = ("Panorama images (*.jpg;*.jpeg;*.png;*.tif;*.tiff)",
                 "All files (*.*)")
PROJECT_FILTERS = ("TLS Pie project (*.tlspie)", "All files (*.*)")
#: ⛔ THE ORDER IS THE RECOMMENDATION. LAZ first because it is the same points
#: as LAS in a third of the space and every reader that takes one takes the
#: other; PLY last because it is the one anything will open when nothing else
#: will; E57 before it because it keeps the stations apart. These are the
#: four `export.writer_for` can actually write, and a filter offering a fifth
#: would be a dialog that leads to an error message.
CLOUD_FILTERS = ("LAZ point cloud (*.laz)", "LAS point cloud (*.las)",
                 "E57 point cloud with stations (*.e57)",
                 "PLY point cloud (*.ply)", "All files (*.*)")


def pick_files(title="Add a scan"):
    """
    A native file dialog from the running window. [] if cancelled.

    ⛔ A FAILURE IS NOT A CANCELLATION. This used to answer both with [], so a
    dialog that raised was indistinguishable from an operator who changed their
    mind -- and the page, quite correctly, did nothing about it. Errors are
    raised now; the route turns them into a message on screen.
    """
    win = WINDOW[0]
    if win is None:
        return []
    import webview
    chosen = win.create_file_dialog(
        webview.OPEN_DIALOG, allow_multiple=True, file_types=CAPTURE_FILTERS)
    return list(chosen or [])


def pick_folder(title="Choose a folder"):
    """One folder from the running window. '' if cancelled."""
    win = WINDOW[0]
    if win is None:
        return ""
    import webview
    chosen = win.create_file_dialog(webview.FOLDER_DIALOG)
    got = list(chosen or [])
    return got[0] if got else ""


def pick_image(title="Add a 360 photo"):
    """One equirectangular image from the running window. [] if cancelled."""
    win = WINDOW[0]
    if win is None:
        return []
    import webview
    chosen = win.create_file_dialog(
        webview.OPEN_DIALOG, allow_multiple=False, file_types=IMAGE_FILTERS)
    return list(chosen or [])


def pick_project(save=False, title=None):
    """
    A native dialog for a .tlspie project file. '' if cancelled.

    ⚠ SAVE AND OPEN ARE THE SAME CALL WITH A DIFFERENT DIALOG TYPE, and the save
    one returns a plain string while the open one returns a tuple -- pywebview
    does not smooth that over, and treating the string as a sequence gives you
    its first character as a path.

    ⛔ AND IT NO LONGER SWALLOWS ITS OWN FAILURES. `except Exception: return ""`
    meant a raised dialog and a cancelled one arrived at the page identically,
    and "cancelled is not a failure" is the one branch that must stay silent --
    so a real fault was routed straight into the only path designed to say
    nothing. That is how a broken Save button looked like a working one.
    """
    win = WINDOW[0]
    if win is None:
        return ""
    import webview
    if save:
        chosen = win.create_file_dialog(
            webview.SAVE_DIALOG, save_filename="scan project.tlspie",
            file_types=PROJECT_FILTERS)
    else:
        chosen = win.create_file_dialog(
            webview.OPEN_DIALOG, allow_multiple=False,
            file_types=PROJECT_FILTERS)
    if not chosen:
        return ""
    if isinstance(chosen, str):
        return chosen
    return chosen[0]


def pick_cloud_out(suggest="merged.laz", folder="", title=None):
    """
    A native Save-as dialog for the merged cloud. '' if cancelled.

    ⛔⛔ THERE WAS NO WAY TO CHOOSE WHERE THE EXPORT WENT, and that is most of
    what "the export button does not work" meant. The path was decided once, at
    launch, from whatever file the program was opened with -- and for a Studio
    started from its own icon that is `~/tlspie_merged.laz`, a file in a folder
    the operator has no reason to look in. It wrote, it reported the path in a
    line of status text, and the cloud was never found.

    ⚠ The save dialog returns a plain string where the open one returns a
    tuple; see `pick_project`, which has the same seam. And a raised dialog
    must not be swallowed into the same empty string as a cancelled one --
    that is how a broken Save button once looked like a working one.
    """
    win = WINDOW[0]
    if win is None:
        return ""
    import webview
    # ⭐ OPENS WHERE THE WORK IS. A save dialog that starts in the last place
    # Windows happened to use is how a file ends up somewhere nobody looks --
    # which is the fault this whole function exists to fix, so it would be a
    # poor thing to reintroduce one line further down.
    where = folder if folder and os.path.isdir(folder) else ""
    chosen = win.create_file_dialog(
        webview.SAVE_DIALOG, directory=where, save_filename=suggest,
        file_types=CLOUD_FILTERS)
    if not chosen:
        return ""
    return chosen if isinstance(chosen, str) else chosen[0]


def show(url, title="TLS-Pie Studio", width=1400, height=900, on_close=None):
    """
    Open `url` in a native window and block until it is closed.

    Falls back to the default browser when WebView2 is unavailable, and says so,
    because a silent fallback would look like the native window failing to
    appear at all.
    """
    if not have_native():
        print("No WebView2 runtime found; opening in your browser instead.")
        print("  %s" % url)
        sys.stdout.flush()
        webbrowser.open(url)
        return False

    import webview
    window = webview.create_window(title, url, width=width, height=height,
                                   resizable=True, text_select=False)
    WINDOW[0] = window
    if on_close is not None:
        window.events.closed += on_close
    try:
        # gui=None lets pywebview pick; on Windows that is edgechromium.
        webview.start()
    except Exception as exc:                             # noqa: BLE001
        print("Native window failed (%s); opening in your browser." % exc)
        print("  %s" % url)
        sys.stdout.flush()
        webbrowser.open(url)
        return False
    return True


# --- file association -------------------------------------------------------
# Opt-in, per-user, and reversible. Writing to HKCU rather than HKLM means no
# administrator prompt and no effect on anyone else who uses the machine.
#
# ⚠ .pcap IS NOT CLAIMED BY DEFAULT. It belongs to Wireshark by long convention,
# and quietly taking it from someone who also does network work would be a
# genuinely annoying thing to do behind their back. It is offered separately.
PROG_ID = "KizimTLSPie.Cloud"
# .tlspie is ours alone -- nothing else on earth claims it -- so it leads.
SAFE_EXTS = (".tlspie", ".las", ".laz", ".ply")
CONTESTED_EXTS = (".pcap",)


#: Where Windows keeps its per-application graphics choice (Settings > System
#: > Display > Graphics): one string value per program, NAMED BY THE FULL PATH
#: of its exe. `2` is High performance. It lives under the current user, so
#: writing it needs no elevation.
GPU_PREF_KEY = r"Software\Microsoft\DirectX\UserGpuPreferences"
GPU_PREF_FAST = "GpuPreference=2;"


def webview2_exes():
    """Every installed WebView2 runtime exe -- one per version folder."""
    found = []
    for base in (os.environ.get("ProgramFiles(x86)"),
                 os.environ.get("ProgramFiles"),
                 os.environ.get("LOCALAPPDATA")):
        if not base:
            continue
        app = os.path.join(base, "Microsoft", "EdgeWebView", "Application")
        try:
            names = os.listdir(app)
        except OSError:
            continue
        for name in sorted(names):
            exe = os.path.join(app, name, "msedgewebview2.exe")
            if os.path.isfile(exe) and exe not in found:
                found.append(exe)
    return found


def prefer_fast_gpu(exes=None, subkey=GPU_PREF_KEY):
    """
    Ask Windows to draw Studio's window on the strong card, every start.

    ⛔⛔ THE FIX THAT UNDID ITSELF. On a laptop with two GPUs Windows hands
    WebView2 windows the power-saving chip, so a 46M-point view was drawn by
    the integrated Radeon while the RTX sat idle and one turn of the cloud
    hung the program (studio.log, 2026-08-27). The lever was the per-app
    graphics setting on `msedgewebview2.exe`, set by hand -- and it is keyed
    on the exe's FULL PATH, which carries the WebView2 VERSION. WebView2
    updates itself in the background; on 2026-09-08 it had moved from
    151.0.4129.107 to 152.0.4191.66, the old entry matched nothing, and the
    freeze was back with no change to Studio at all. So Studio now writes the
    entry itself for whichever versions are installed, before the window is
    opened. ⭐ IT FILLS A GAP AND DOES NOT OVERRULE A CHOICE: a value that is
    already there, whatever it says, is left alone and reported.

    Returns [(exe, "set" | "kept" | "left <value>")], or None when the
    registry could not be reached (and on anything that is not Windows).
    """
    if os.name != "nt":
        return None
    import winreg

    if exes is None:
        exes = webview2_exes()
    out = []
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, subkey) as key:
            for exe in exes:
                try:
                    current = winreg.QueryValueEx(key, exe)[0]
                except OSError:
                    current = None
                if current == GPU_PREF_FAST:
                    out.append((exe, "kept"))
                elif current:
                    out.append((exe, "left %s" % current))
                else:
                    winreg.SetValueEx(key, exe, 0, winreg.REG_SZ,
                                      GPU_PREF_FAST)
                    out.append((exe, "set"))
    except OSError:
        return None
    return out


def associate(exe_path, extensions=SAFE_EXTS, remove=False,
              classes=r"Software\Classes"):
    """
    Make `exe_path` the default opener for these extensions, for this user.

    `classes` is the key the associations live under; the suite points it at
    a scratch key so the machine's own associations are never touched.
    """
    if os.name != "nt":
        return False, "file association is a Windows feature"
    import winreg

    root = winreg.HKEY_CURRENT_USER
    try:
        if remove:
            return _unassociate(winreg, root, classes, extensions)

        with winreg.CreateKey(root, r"%s\%s\shell\open\command"
                              % (classes, PROG_ID)) as key:
            winreg.SetValueEx(key, None, 0, winreg.REG_SZ,
                              '"%s" "%%1"' % exe_path)
        with winreg.CreateKey(root, r"%s\%s" % (classes, PROG_ID)) as key:
            winreg.SetValueEx(key, None, 0, winreg.REG_SZ, "TLS-Pie point cloud")
        for ext in extensions:
            with winreg.CreateKey(root, r"%s\%s" % (classes, ext)) as key:
                winreg.SetValueEx(key, None, 0, winreg.REG_SZ, PROG_ID)
        return True, "opening %s with this program" % ", ".join(extensions)
    except OSError as exc:
        return False, str(exc)


def _unassociate(winreg, root, classes, extensions):
    """
    Take back this program's claim on each extension, and only that.

    ⛔⛔ THE EXTENSION KEY IS NOT OURS TO DELETE, AND TRYING TO WAS HOW THE
    REMOVAL FAILED SILENTLY. `DeleteKey` refuses a key that has subkeys, and
    Windows and other programs keep theirs there (`OpenWithProgids`,
    `ShellNew`); the refusal was swallowed and "removed" reported while the
    extension still opened with this program (the 45th pass's sweep,
    `desktop.py:280`). So the default value is cleared only when it names
    this program, the key itself goes only once nothing else lives in it,
    and anything that could not be taken back is named, not swallowed.
    """
    left = []
    for ext in extensions:
        path = r"%s\%s" % (classes, ext)
        try:
            key = winreg.OpenKey(root, path, 0,
                                 winreg.KEY_READ | winreg.KEY_SET_VALUE)
        except FileNotFoundError:
            continue                    # nothing there, so nothing of ours
        except OSError as exc:
            left.append("%s (%s)" % (ext, exc))
            continue
        with key:
            try:
                ours = winreg.QueryValueEx(key, "")[0] == PROG_ID
            except OSError:
                ours = False
            if ours:
                try:
                    winreg.DeleteValue(key, "")
                except OSError as exc:
                    left.append("%s (%s)" % (ext, exc))
                    continue
            subkeys, values, _when = winreg.QueryInfoKey(key)
        if ours and not subkeys and not values:
            try:
                winreg.DeleteKey(root, path)
            except OSError:
                pass            # emptied already: nothing of ours is left in it
    # The program's own entry is ours entirely, and goes leaf first.
    for sub in (r"\shell\open\command", r"\shell\open", r"\shell", ""):
        try:
            winreg.DeleteKey(root, r"%s\%s%s" % (classes, PROG_ID, sub))
        except FileNotFoundError:
            pass
        except OSError as exc:
            left.append("%s (%s)" % (PROG_ID, exc))
            break
    if left:
        return False, "could not take back: %s" % "; ".join(left)
    return True, "associations removed for %s" % ", ".join(extensions)
