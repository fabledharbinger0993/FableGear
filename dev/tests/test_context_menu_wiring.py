"""The right-click menu: the shared engine loads before the rooms that register with it."""
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "fablegear"
INDEX = (APP / "templates" / "index.html").read_text(encoding="utf-8")
SHARED = (APP / "static" / "shared" / "context_menu.js").read_text(encoding="utf-8")
ROOM = (APP / "static" / "record_room" / "context_menu.js").read_text(encoding="utf-8")


def test_shared_menu_loads_before_record_room_registrations():
    shared = INDEX.index("/static/shared/context_menu.js")
    room = INDEX.index("/static/record_room/context_menu.js")
    assert shared < room


def test_controls_css_loads_after_the_sheets_it_overrides():
    assert INDEX.index("/static/fablegear.css") < INDEX.index("/static/shared/neon_skin.css") \
        < INDEX.index("/static/shared/controls.css")


def test_record_room_registers_instead_of_listening_itself():
    assert "addEventListener('contextmenu'" not in ROOM
    assert ROOM.count("fgRegisterContextMenu(") >= 5
    assert SHARED.count("addEventListener('contextmenu'") == 1


def test_destructive_items_come_last_in_their_menu():
    assert ROOM.index("'Export as Rekordbox XML'") < ROOM.index("label: `Delete ${kind}…`")
    assert ROOM.index("'Create duplicate'") < ROOM.index("'Remove from library…'")


def test_a_control_that_handles_its_own_right_click_is_left_alone():
    # Deck hot-cue pads clear on right-click and call preventDefault themselves.
    assert "e.defaultPrevented" in SHARED
