"""Aevora Welcome Center (native GTK 3 application)."""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import system

LOGO = "/usr/share/pixmaps/aevora.png"
INSTALLER = "calamares-install-debian"

# (label, description, command) — each button is disabled when its program
# is not installed, so the window never offers a launcher that cannot start.
SHORTCUTS = (
    ("App Center", "Install curated Debian applications", ["aevora-app-center"]),
    ("Software Updates", "Check for and install system updates", ["gpk-update-viewer"]),
    ("Settings", "Display, keyboard, appearance and more", ["xfce4-settings-manager"]),
    ("Network", "Wi-Fi, Ethernet and VPN connections", ["nm-connection-editor"]),
    ("Files", "Browse your files", ["thunar"]),
    ("Web Browser", "Firefox ESR", ["firefox-esr"]),
    ("Terminal", "Command line", ["xfce4-terminal"]),
    ("Text Editor", "Mousepad", ["mousepad"]),
    ("System Monitor", "Running programs and resource use", ["xfce4-taskmanager"]),
    ("Disks", "Drives, partitions and disk images", ["gnome-disks"]),
)


def launch(command: list[str]) -> bool:
    if shutil.which(command[0]) is None:
        return False
    subprocess.Popen(command, start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def _runtime_marker(name: str) -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/aevora-{os.getuid()}"
    return Path(runtime) / f"aevora-{name}"


def _claim_once(name: str) -> bool:
    """True the first time in this boot session (markers live in the runtime dir)."""
    marker = _runtime_marker(name)
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch(exist_ok=False)
    except FileExistsError:
        return False
    except OSError:
        return True
    return True


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="aevora-welcome")
    parser.add_argument("--autostart", action="store_true",
                        help="session autostart mode (honours 'show at startup')")
    parser.add_argument("--hardware", action="store_true", help="open the hardware summary")
    args = parser.parse_args(argv)

    cmdline = system.read_cmdline()
    live = system.is_live_session(cmdline)
    show_hardware = args.hardware
    if args.autostart:
        if live and system.INSTALL_FLAG in cmdline and _claim_once("autoinstall"):
            launch([INSTALLER])
        if live and system.HARDWARE_TEST_FLAG in cmdline:
            show_hardware = True
        if not live and system.welcome_hidden_marker().exists():
            return 0

    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import GdkPixbuf, GLib, Gtk

    os_release = system.read_os_release()
    window = Gtk.Window(title="Welcome to Aevora OS")
    window.set_default_size(760, 560)
    window.set_position(Gtk.WindowPosition.CENTER)
    window.set_icon_name("aevora")
    window.connect("destroy", Gtk.main_quit)

    outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    outer.set_border_width(18)
    window.add(outer)

    header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
    if os.path.exists(LOGO):
        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(LOGO, 72, 72, True)
        header.pack_start(Gtk.Image.new_from_pixbuf(pixbuf), False, False, 0)
    titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
    title = Gtk.Label(xalign=0)
    title.set_markup(f"<span size='x-large' weight='bold'>Welcome to "
                     f"{GLib.markup_escape_text(os_release.get('PRETTY_NAME', 'Aevora OS'))}</span>")
    titles.pack_start(title, False, False, 0)
    subtitle = Gtk.Label(xalign=0, wrap=True)
    subtitle.set_text(
        "You are running the live system. Nothing on this computer changes until you install."
        if live else "Your system is ready. Here are a few places to start."
    )
    titles.pack_start(subtitle, False, False, 0)
    header.pack_start(titles, True, True, 0)
    outer.pack_start(header, False, False, 0)

    stack = Gtk.Stack()
    switcher = Gtk.StackSwitcher(stack=stack)
    outer.pack_start(switcher, False, False, 0)
    outer.pack_start(stack, True, True, 0)

    start_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    if live:
        install = Gtk.Button(label="Install Aevora OS")
        install.get_style_context().add_class("suggested-action")
        install.set_sensitive(shutil.which(INSTALLER) is not None)
        install.connect("clicked", lambda _button: launch([INSTALLER]))
        start_page.pack_start(install, False, False, 0)
    grid = Gtk.Grid(column_spacing=10, row_spacing=10, column_homogeneous=True)
    for index, (label, description, command) in enumerate(SHORTCUTS):
        button = Gtk.Button()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        name = Gtk.Label(xalign=0)
        name.set_markup(f"<b>{GLib.markup_escape_text(label)}</b>")
        detail = Gtk.Label(label=description, xalign=0, wrap=True)
        box.pack_start(name, False, False, 0)
        box.pack_start(detail, False, False, 0)
        button.add(box)
        available = shutil.which(command[0]) is not None
        button.set_sensitive(available)
        if not available:
            button.set_tooltip_text(f"{command[0]} is not installed")
        button.connect("clicked", lambda _button, argv=command: launch(argv))
        grid.attach(button, index % 2, index // 2, 1, 1)
    start_page.pack_start(grid, False, False, 0)
    stack.add_titled(start_page, "start", "Get started")

    hardware_page = Gtk.ListBox()
    hardware_page.set_selection_mode(Gtk.SelectionMode.NONE)
    for fact in system.hardware_summary():
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        row.set_border_width(6)
        key = Gtk.Label(xalign=0)
        key.set_markup(f"<b>{GLib.markup_escape_text(fact.label)}</b>")
        key.set_size_request(120, -1)
        value = Gtk.Label(label=fact.value, xalign=0, wrap=True, selectable=True)
        row.pack_start(key, False, False, 0)
        row.pack_start(value, True, True, 0)
        hardware_page.add(row)
    scrolled = Gtk.ScrolledWindow()
    scrolled.add(hardware_page)
    stack.add_titled(scrolled, "hardware", "This computer")

    about = Gtk.Label(xalign=0, yalign=0, wrap=True, selectable=True)
    about.set_text("\n".join(
        f"{key}: {os_release.get(key, 'unknown')}"
        for key in ("NAME", "VERSION", "ID", "ID_LIKE", "VERSION_CODENAME")
    ))
    stack.add_titled(about, "about", "About")

    footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    if not live:
        marker = system.welcome_hidden_marker()
        startup = Gtk.CheckButton(label="Show this window at startup")
        startup.set_active(not marker.exists())

        def toggle(button: Gtk.CheckButton) -> None:
            if button.get_active():
                marker.unlink(missing_ok=True)
            else:
                marker.parent.mkdir(parents=True, exist_ok=True)
                marker.touch()

        startup.connect("toggled", toggle)
        footer.pack_start(startup, False, False, 0)
    close = Gtk.Button(label="Close")
    close.connect("clicked", lambda _button: window.destroy())
    footer.pack_end(close, False, False, 0)
    outer.pack_start(footer, False, False, 0)

    window.show_all()
    if show_hardware:
        stack.set_visible_child_name("hardware")
    Gtk.main()
    return 0


def main() -> None:
    sys.exit(run())
