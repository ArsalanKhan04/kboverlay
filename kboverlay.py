#!/usr/bin/env python3
"""
kboverlay.py — Keyboard layer overlay for i3 (X11) and Hyprland (Wayland)
Displays your ZMK split keyboard layer images in a borderless top-right window.

Usage:
    python3 kboverlay.py          # Run daemon
    python3 kboverlay.py --cycle  # Advance one step (call from i3/hyprland keybind)

Hotkey cycles:  layer 0 → layer 1 → layer 2 → hidden → layer 0 → ...

i3 config:
    bindsym $mod+slash exec --no-startup-id python3 /path/kboverlay.py --cycle
    exec --no-startup-id python3 /path/kboverlay.py

hyprland.conf:
    bind = SUPER, slash, exec, python3 /path/kboverlay.py --cycle
    exec-once = python3 /path/kboverlay.py

Dependencies:
    python-gobject  python-xlib  python-pillow
    gtk-layer-shell          (Wayland / Hyprland — from the 'extra' repo)
"""

import os
import sys
import signal
import socket
import threading

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, Gdk, GdkPixbuf, GLib

# ─── Session detection ────────────────────────────────────────────────────────


def _is_wayland() -> bool:
    return os.environ.get("WAYLAND_DISPLAY") is not None


IS_WAYLAND = _is_wayland()

# Try to import GtkLayerShell — only available after gtk-layer-shell is installed
if IS_WAYLAND:
    try:
        gi.require_version("GtkLayerShell", "0.1")
        from gi.repository import GtkLayerShell

        HAS_LAYER_SHELL = True
    except (ValueError, ImportError):
        GtkLayerShell = None
        HAS_LAYER_SHELL = False
        print(
            "[kboverlay] WARNING: gtk-layer-shell not installed.\n"
            "  Install it with:  sudo pacman -S gtk-layer-shell\n"
            "  Without it the overlay may not position correctly on Wayland.",
            file=sys.stderr,
        )
else:
    GtkLayerShell = None
    HAS_LAYER_SHELL = False
    # Only import Xlib on X11
    from Xlib import X, XK, display as xdisplay

# ─── Paths ────────────────────────────────────────────────────────────────────

SCRIPT_DIR = os.path.dirname(os.path.realpath(__file__))
SOCKET_FILE = "/tmp/kboverlay.sock"

IMAGES = {
    0: os.path.join(SCRIPT_DIR, "layer_0.jpeg"),
    1: os.path.join(SCRIPT_DIR, "layer_1.jpeg"),
    2: os.path.join(SCRIPT_DIR, "layer_2.jpeg"),
}

NUM_LAYERS = len(IMAGES)
OVERLAY_WIDTH_FRACTION = 0.40
MARGIN = 16  # px from screen edge

LAYER_LABELS = {
    0: "Layer 0 — Base",
    1: "Layer 1 — Fn / Mouse",
    2: "Layer 2 — BT / System",
}

# ─── IPC: cycle via socket ────────────────────────────────────────────────────


def send_cycle() -> bool:
    """Send cycle command to a running daemon. Returns True if delivered."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.connect(SOCKET_FILE)
            s.sendall(b"cycle\n")
        return True
    except (FileNotFoundError, ConnectionRefusedError):
        return False


def start_ipc_server(cycle_callback):
    """Listen on UNIX socket for cycle commands."""
    if os.path.exists(SOCKET_FILE):
        os.unlink(SOCKET_FILE)

    def _serve():
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as srv:
            srv.bind(SOCKET_FILE)
            srv.listen(5)
            srv.settimeout(1.0)
            while True:
                try:
                    conn, _ = srv.accept()
                    with conn:
                        data = conn.recv(64).decode().strip()
                        if data == "cycle":
                            GLib.idle_add(cycle_callback)
                except socket.timeout:
                    continue
                except OSError:
                    break

    threading.Thread(target=_serve, daemon=True).start()


# ─── Global hotkey (X11 only) ─────────────────────────────────────────────────


def start_hotkey_listener(cycle_callback):
    """
    Grab Super+/ globally via Xlib and call cycle_callback when pressed.
    No-op on Wayland — the compositor keybind calls --cycle instead.
    """
    if IS_WAYLAND:
        return

    def _listen():
        d = xdisplay.Display()
        root = d.screen().root
        slash_kc = d.keysym_to_keycode(XK.string_to_keysym("slash"))
        super_mod = X.Mod4Mask
        for extra in [0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask]:
            root.grab_key(
                slash_kc, super_mod | extra, True, X.GrabModeAsync, X.GrabModeAsync
            )
        root.change_attributes(event_mask=X.KeyPressMask)
        while True:
            ev = d.next_event()
            if ev.type == X.KeyPress:
                if ev.detail == slash_kc and (ev.state & super_mod):
                    GLib.idle_add(cycle_callback)

    threading.Thread(target=_listen, daemon=True).start()


# ─── GTK Overlay Window ───────────────────────────────────────────────────────


class OverlayWindow:
    def __init__(self):
        self.visible = False
        self.current_layer = 0

        # ── Pre-load and scale images ─────────────────────────────────────────
        screen = Gdk.Screen.get_default()
        screen_w = screen.get_width()
        target_w = int(screen_w * OVERLAY_WIDTH_FRACTION)

        self.pixbufs = {}
        for layer, path in IMAGES.items():
            if not os.path.exists(path):
                print(f"[kboverlay] WARNING: image not found: {path}", file=sys.stderr)
                continue
            pb = GdkPixbuf.Pixbuf.new_from_file(path)
            scale = target_w / pb.get_width()
            pb = pb.scale_simple(
                target_w, int(pb.get_height() * scale), GdkPixbuf.InterpType.BILINEAR
            )
            self.pixbufs[layer] = pb

        if not self.pixbufs:
            print("[kboverlay] ERROR: No layer images found. Exiting.", file=sys.stderr)
            sys.exit(1)

        sample = self.pixbufs[min(self.pixbufs)]
        img_w = sample.get_width()

        # ── Build window ──────────────────────────────────────────────────────
        if IS_WAYLAND and HAS_LAYER_SHELL:
            # TOPLEVEL so GtkLayerShell can manage it as a layer surface
            self.win = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        else:
            # POPUP for proper always-on-top / no-decoration on X11
            self.win = Gtk.Window(type=Gtk.WindowType.POPUP)

        self.win.set_decorated(False)
        self.win.set_skip_taskbar_hint(True)
        self.win.set_skip_pager_hint(True)
        self.win.set_app_paintable(True)
        self.win.set_resizable(False)

        visual = self.win.get_screen().get_rgba_visual()
        if visual:
            self.win.set_visual(visual)

        if IS_WAYLAND and HAS_LAYER_SHELL:
            self._setup_layer_shell()
        else:
            self.win.set_keep_above(True)
            self.win.move(screen_w - img_w - MARGIN, MARGIN)

        # ── Layout ────────────────────────────────────────────────────────────
        vbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)

        self.label = Gtk.Label()
        self.label.set_halign(Gtk.Align.START)
        self.label.set_margin_start(10)
        self.label.set_margin_top(6)
        self.label.set_margin_bottom(4)
        self._refresh_label()

        self.image = Gtk.Image()
        self._refresh_image()

        evbox = Gtk.EventBox()
        evbox.add(self.image)
        evbox.connect("button-press-event", lambda *_: self.hide())

        vbox.pack_start(self.label, False, False, 0)
        vbox.pack_start(evbox, True, True, 0)

        self.win.add(vbox)
        self.win.connect("draw", self._on_draw)
        self.win.connect("key-press-event", self._on_key_press)
        self.win.add_events(Gdk.EventMask.KEY_PRESS_MASK)
        self.win.set_focus_on_map(True)

    # ── Wayland layer-shell setup ─────────────────────────────────────────────

    def _setup_layer_shell(self):
        GtkLayerShell.init_for_window(self.win)
        GtkLayerShell.set_layer(self.win, GtkLayerShell.Layer.TOP)
        GtkLayerShell.set_anchor(self.win, GtkLayerShell.Edge.TOP, True)
        GtkLayerShell.set_anchor(self.win, GtkLayerShell.Edge.RIGHT, True)
        GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.TOP, MARGIN)
        GtkLayerShell.set_margin(self.win, GtkLayerShell.Edge.RIGHT, MARGIN)
        # -1 = don't reserve any exclusive zone (float above everything)
        GtkLayerShell.set_exclusive_zone(self.win, -1)
        # Allow keyboard input so Esc works
        GtkLayerShell.set_keyboard_mode(self.win, GtkLayerShell.KeyboardMode.ON_DEMAND)

    # ── Drawing ───────────────────────────────────────────────────────────────

    def _on_draw(self, widget, cr):
        w = widget.get_allocated_width()
        h = widget.get_allocated_height()
        r = 10
        cr.set_operator(1)  # OVER
        cr.set_source_rgba(0.07, 0.07, 0.07, 0.88)
        cr.move_to(r, 0)
        cr.line_to(w - r, 0)
        cr.arc(w - r, r, r, -1.5708, 0)
        cr.line_to(w, h - r)
        cr.arc(w - r, h - r, r, 0, 1.5708)
        cr.line_to(r, h)
        cr.arc(r, h - r, r, 1.5708, 3.14159)
        cr.line_to(0, r)
        cr.arc(r, r, r, 3.14159, -1.5708)
        cr.close_path()
        cr.fill()
        return False

    # ── Input ─────────────────────────────────────────────────────────────────

    def _on_key_press(self, widget, event):
        if event.keyval == Gdk.KEY_Escape:
            self.hide()
        return True

    # ── Layer management ──────────────────────────────────────────────────────

    def _refresh_image(self):
        pb = self.pixbufs.get(self.current_layer) or self.pixbufs.get(0)
        if pb:
            self.image.set_from_pixbuf(pb)

    def _refresh_label(self):
        name = LAYER_LABELS.get(self.current_layer, f"Layer {self.current_layer}")
        self.label.set_markup(
            f'<span foreground="white" size="small"><b>{name}</b>'
            f'  <span foreground="#888">  Esc / click to close</span></span>'
        )

    def set_layer(self, layer: int):
        self.current_layer = layer % NUM_LAYERS
        self._refresh_image()
        self._refresh_label()

    # ── Visibility ────────────────────────────────────────────────────────────

    def show(self):
        self.visible = True
        self._refresh_image()
        self._refresh_label()
        self.win.show_all()
        self.win.present()
        self.win.grab_focus()

    def hide(self):
        self.visible = False
        self.win.hide()

    def cycle(self):
        """layer 0 → 1 → 2 → hidden → layer 0 → ..."""
        if not self.visible:
            self.set_layer(0)
            self.show()
        elif self.current_layer < NUM_LAYERS - 1:
            self.set_layer(self.current_layer + 1)
        else:
            self.hide()


# ─── Main ─────────────────────────────────────────────────────────────────────


def main():
    import argparse

    parser = argparse.ArgumentParser(description="Keyboard layer overlay")
    parser.add_argument(
        "--cycle",
        action="store_true",
        help="Advance one step (sends to running daemon, or starts one)",
    )
    args = parser.parse_args()

    if args.cycle:
        if send_cycle():
            print("[kboverlay] Cycle sent to running daemon.")
            return
        print("[kboverlay] No daemon found, starting...")

    backend = (
        "Wayland + layer-shell"
        if IS_WAYLAND and HAS_LAYER_SHELL
        else "Wayland (no layer-shell — install gtk-layer-shell for proper positioning)"
        if IS_WAYLAND
        else "X11"
    )
    print(f"[kboverlay] Backend: {backend}")

    overlay = OverlayWindow()

    if args.cycle:
        GLib.idle_add(overlay.cycle)

    start_ipc_server(overlay.cycle)
    start_hotkey_listener(overlay.cycle)  # no-op on Wayland

    signal.signal(signal.SIGINT, lambda *_: Gtk.main_quit())
    signal.signal(signal.SIGTERM, lambda *_: Gtk.main_quit())

    if IS_WAYLAND:
        print("[kboverlay] Running (Wayland). Compositor keybind calls --cycle.")
    else:
        print("[kboverlay] Running (X11). Super+/ cycles: layer 0 → 1 → 2 → off → ...")

    Gtk.main()

    if os.path.exists(SOCKET_FILE):
        os.unlink(SOCKET_FILE)


if __name__ == "__main__":
    main()
