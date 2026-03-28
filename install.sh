#!/usr/bin/env bash
# install.sh — Set up kboverlay for i3 (X11) or Hyprland (Wayland) on Arch Linux
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KBOVERLAY="$SCRIPT_DIR/kboverlay.py"

# Detect compositor
if [ -n "${WAYLAND_DISPLAY:-}" ] || [ "${XDG_SESSION_TYPE:-}" = "wayland" ]; then
    SESSION="wayland"
else
    SESSION="x11"
fi

echo "=== kboverlay installer ==="
echo "  Detected session: $SESSION"
echo ""

# ── 1. Install dependencies ──────────────────────────────────────────────────
echo "[1/3] Checking dependencies..."

check_py() {
    python3 -c "import $1" 2>/dev/null && echo "  ✓ python: $1" || {
        echo "  ✗ $1 not found — installing $2 ..."
        sudo pacman -S --noconfirm "$2"
    }
}

check_py Xlib   python-xlib
check_py PIL    python-pillow
check_py gi     python-gobject

if [ "$SESSION" = "wayland" ]; then
    python3 -c "
import gi
gi.require_version('GtkLayerShell', '0.1')
from gi.repository import GtkLayerShell
" 2>/dev/null && echo "  ✓ gtk-layer-shell" || {
        echo "  ✗ gtk-layer-shell not found — installing..."
        sudo pacman -S --noconfirm gtk-layer-shell
    }
fi

chmod +x "$KBOVERLAY"
echo ""

# ── 2. Compositor-specific keybind + autostart ───────────────────────────────
echo "[2/3] Configuring compositor keybinds..."

if [ "$SESSION" = "wayland" ]; then
    # ── Hyprland ──────────────────────────────────────────────────────────────
    HYPR_CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}/hypr/hyprland.conf"

    if [ ! -f "$HYPR_CONFIG" ]; then
        echo "  WARNING: hyprland.conf not found at $HYPR_CONFIG"
        echo "  Add these lines manually:"
        echo ""
        echo "    bind = SUPER, slash, exec, python3 $KBOVERLAY --cycle"
        echo "    exec-once = python3 $KBOVERLAY"
    else
        if grep -qF "kboverlay" "$HYPR_CONFIG"; then
            echo "  ✓ kboverlay already present in hyprland.conf — skipping"
        else
            cat >> "$HYPR_CONFIG" <<EOF

# kboverlay — keyboard layer overlay
bind = SUPER, slash, exec, python3 $KBOVERLAY --cycle
exec-once = python3 $KBOVERLAY
EOF
            echo "  ✓ Added bind (Super+/) and exec-once to $HYPR_CONFIG"
        fi
    fi

else
    # ── i3 ────────────────────────────────────────────────────────────────────
    I3_CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}/i3/config"

    if [ ! -f "$I3_CONFIG" ]; then
        echo "  WARNING: i3 config not found at $I3_CONFIG"
        echo "  Add these lines manually:"
        echo ""
        echo "    bindsym \$mod+slash exec --no-startup-id python3 $KBOVERLAY --cycle"
        echo "    exec --no-startup-id python3 $KBOVERLAY"
    else
        if grep -qF "kboverlay" "$I3_CONFIG"; then
            echo "  ✓ kboverlay already present in i3 config — skipping"
        else
            cat >> "$I3_CONFIG" <<EOF

# kboverlay — keyboard layer overlay
bindsym \$mod+slash exec --no-startup-id python3 $KBOVERLAY --cycle
exec --no-startup-id python3 $KBOVERLAY
EOF
            echo "  ✓ Added bindsym (Super+/) and exec to $I3_CONFIG"
        fi
    fi
fi

echo ""

# ── 3. Done ──────────────────────────────────────────────────────────────────
echo "[3/3] Done."
echo ""
echo "=== Installation complete ==="
echo ""
if [ "$SESSION" = "wayland" ]; then
    echo "Next steps (Hyprland):"
    echo "  1. Reload config:    hyprctl reload"
    echo "  2. Or test now:      python3 $KBOVERLAY"
else
    echo "Next steps (i3):"
    echo "  1. Reload config:    \$mod+Shift+r"
    echo "  2. Or test now:      python3 $KBOVERLAY"
fi
echo "  3. Cycle layers:     Super+/  (0 → 1 → 2 → off → ...)"
echo "  4. Dismiss:          Esc or click the overlay"
echo ""
