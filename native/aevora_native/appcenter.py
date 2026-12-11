"""Aevora App Center (native GTK 3 application).

Installs and removes curated Debian packages through pkexec + APT, so the
standard PolicyKit administrator prompt protects every change.
"""

from __future__ import annotations

import subprocess
import sys
import threading

from . import catalog


def run() -> int:
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import GLib, Gtk

    window = Gtk.Window(title="Aevora App Center")
    window.set_default_size(720, 560)
    window.set_icon_name("aevora")
    window.connect("destroy", Gtk.main_quit)

    outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
    outer.set_border_width(14)
    window.add(outer)
    status = Gtk.Label(xalign=0, wrap=True)
    outer.pack_start(status, False, False, 0)
    listbox = Gtk.ListBox()
    listbox.set_selection_mode(Gtk.SelectionMode.NONE)
    scrolled = Gtk.ScrolledWindow()
    scrolled.add(listbox)
    outer.pack_start(scrolled, True, True, 0)

    try:
        entries = catalog.load_catalog()
    except catalog.CatalogError as error:
        status.set_text(str(error))
        entries = []
    else:
        status.set_text("Curated applications from the official Debian archive. "
                        "Changes ask for your administrator password.")

    buttons: list[Gtk.Button] = []

    def set_busy(busy: bool) -> None:
        for button in buttons:
            button.set_sensitive(not busy and button.get_name() != "unavailable")

    def refresh_row(entry: catalog.CatalogEntry, state: Gtk.Label, action: Gtk.Button) -> None:
        installed = catalog.is_installed(entry.package)
        state.set_text("Installed" if installed else "Not installed")
        if not entry.available:
            action.set_label("Unavailable")
            action.set_name("unavailable")
            action.set_sensitive(False)
        elif installed:
            action.set_label("Remove")
            action.set_name("remove" if entry.removable else "unavailable")
            action.set_sensitive(entry.removable)
        else:
            action.set_label("Install")
            action.set_name("install")
            action.set_sensitive(True)

    def run_change(entry: catalog.CatalogEntry, state: Gtk.Label, action: Gtk.Button) -> None:
        removing = action.get_name() == "remove"
        command = catalog.remove_command(entry) if removing else catalog.install_command(entry)
        verb = "Removing" if removing else "Installing"
        status.set_text(f"{verb} {entry.name}…")
        set_busy(True)

        def worker() -> None:
            result = subprocess.run(command, capture_output=True, text=True, check=False)

            def finish() -> bool:
                set_busy(False)
                refresh_row(entry, state, action)
                if result.returncode == 0:
                    status.set_text(f"{entry.name}: done.")
                else:
                    status.set_text(f"{entry.name}: {catalog.describe_failure(result)}")
                return False

            GLib.idle_add(finish)

        threading.Thread(target=worker, daemon=True).start()

    for entry in entries:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        row.set_border_width(8)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        name = Gtk.Label(xalign=0)
        name.set_markup(f"<b>{GLib.markup_escape_text(entry.name)}</b>  "
                        f"<small>{GLib.markup_escape_text(entry.category)}</small>")
        description = Gtk.Label(label=entry.description, xalign=0, wrap=True)
        text.pack_start(name, False, False, 0)
        text.pack_start(description, False, False, 0)
        row.pack_start(text, True, True, 0)
        state = Gtk.Label()
        row.pack_start(state, False, False, 0)
        action = Gtk.Button()
        row.pack_start(action, False, False, 0)
        action.connect("clicked", lambda button, e=entry, s=state: run_change(e, s, button))
        buttons.append(action)
        refresh_row(entry, state, action)
        listbox.add(row)

    window.show_all()
    Gtk.main()
    return 0


def main() -> None:
    sys.exit(run())
