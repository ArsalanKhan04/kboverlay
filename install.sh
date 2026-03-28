#!/usr/bin/env bash
# install.sh — Set up kboverlay for i3 on Arch Linux
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KBOVERLAY="$SCRIPT_DIR/kboverlay.py"
I3_CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}/i3/config"

echo "=== kboverlay installer ==="
echo ""

# ── 1. Check / install dependencies ─────────────────────────────────────────
echo "[1/3] Checking dependencies..."

check_pkg() {
    python3 -c "import $1" 2>/dev/null && echo "  ✓ $1" || {
        echo "  ✗ $1 not found — installing..."
        sudo pacman -S --noconfirm "$2"
    }
}

check_pkg Xlib python-xlib
check_pkg PIL python-pillow
check_pkg gi python-gobject

echo ""

# ── 2. Make script executable ────────────────────────────────────────────────
echo "[2/3] Setting executable bit on kboverlay.py..."
chmod +x "$KBOVERLAY"
echo "  ✓ Done"
echo ""

# ── 3. Add i3 keybind + autostart ───────────────────────────────────────────
echo "[3/3] Configuring i3..."

if [ ! -f "$I3_CONFIG" ]; then
    echo "  WARNING: i3 config not found at $I3_CONFIG"
    echo "  Skipping i3 integration. Add these lines manually:"
    echo ""
    echo "    bindsym \$mod+slash exec --no-startup-id python3 $KBOVERLAY --cycle"
    echo "    exec --no-startup-id python3 $KBOVERLAY"
    echo ""
else
    KEYBIND_LINE="bindsym \$mod+slash exec --no-startup-id python3 $KBOVERLAY --cycle"
    AUTOSTART_LINE="exec --no-startup-id python3 $KBOVERLAY"

    if grep -qF "kboverlay" "$I3_CONFIG"; then
        echo "  ✓ kboverlay already present in i3 config — skipping"
    else
        echo "" >> "$I3_CONFIG"
        echo "# kboverlay — keyboard layer overlay" >> "$I3_CONFIG"
        echo "$KEYBIND_LINE" >> "$I3_CONFIG"
        echo "$AUTOSTART_LINE" >> "$I3_CONFIG"
        echo "  ✓ Added keybind (Super+/) and autostart to $I3_CONFIG"
    fi
fi

echo ""
echo "=== Installation complete ==="
echo ""
echo "Next steps:"
echo "  1. Reload i3:        \$mod+Shift+r"
echo "  2. Or test now:      python3 $KBOVERLAY"
echo "  3. Cycle layers:     Super+/  (0 → 1 → 2 → off → ...)"
echo "  4. Dismiss:          Esc or click the overlay"
echo ""
