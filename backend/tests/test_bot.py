import pytest

from backend import bot, config, crud


def test_parse_add_ddmm():
    a = bot.parse_command("add Maria 25/05")
    assert a.kind == "add"
    assert a.name == "Maria"
    assert (a.day, a.month, a.year) == (25, 5, None)


def test_parse_add_with_year_and_multiword_name():
    a = bot.parse_command("add Maria Jose 25/05/1990")
    assert a.kind == "add"
    assert a.name == "Maria Jose"
    assert (a.day, a.month, a.year) == (25, 5, 1990)


def test_parse_add_iso():
    a = bot.parse_command("add Bob 1990-12-31")
    assert (a.day, a.month, a.year) == (31, 12, 1990)


def test_parse_add_invalid_date():
    a = bot.parse_command("add Maria 99/99")
    assert a.kind == "error"


@pytest.mark.parametrize("day,month", [(31, 2), (30, 2), (31, 4), (31, 6), (31, 9), (31, 11)])
@pytest.mark.parametrize("date_format", ["{day:02}/{month:02}", "{day:02}/{month:02}/2024", "2024-{month:02}-{day:02}"])
def test_reject_impossible_calendar_dates(db, day, month, date_format):
    token = date_format.format(day=day, month=month)
    reply = bot.handle_message(db, "525500001111", f"agregar María {token}")
    assert reply == "Fecha inválida. Usa DD/MM o DD/MM/AAAA. Ejemplo: 25/05"
    user = crud.get_or_create_user_by_phone(db, "525500001111")
    assert crud.list_contacts(db, user.id) == []


@pytest.mark.parametrize("token", [
    "29/02/2023", "2023-02-29", "29/02/1900", "1900-02-29",
    "01/01/0000", "0000-01-01", "01/01/10000", "01/01/99999999999999999999",
])
def test_parse_add_invalid_year_dates(token):
    action = bot.parse_command(f"agregar María {token}")
    assert action.kind == "error"
    assert action.message == "Fecha inválida. Usa DD/MM o DD/MM/AAAA. Ejemplo: 25/05"


@pytest.mark.parametrize("token,expected", [
    ("29/02", (29, 2, None)),
    ("29/02/2024", (29, 2, 2024)),
    ("2024-02-29", (29, 2, 2024)),
    ("29/02/2000", (29, 2, 2000)),
    ("2000-02-29", (29, 2, 2000)),
    ("28/02/2023", (28, 2, 2023)),
    ("30/04", (30, 4, None)),
    ("31/12", (31, 12, None)),
    ("25/05", (25, 5, None)),
    ("25/05/1990", (25, 5, 1990)),
])
def test_parse_add_valid_calendar_dates(token, expected):
    action = bot.parse_command(f"agregar María {token}")
    assert action.kind == "add"
    assert (action.day, action.month, action.year) == expected


def test_parse_add_missing_date():
    assert bot.parse_command("add Maria").kind == "error"


def test_parse_list_and_help_aliases():
    assert bot.parse_command("list").kind == "list"
    assert bot.parse_command("lista").kind == "list"
    assert bot.parse_command("hola").kind == "help"
    assert bot.parse_command("help").kind == "help"
    assert bot.parse_command("").kind == "help"


def test_parse_delete_by_name_and_id():
    by_name = bot.parse_command("delete Maria")
    assert by_name.kind == "delete" and by_name.name == "Maria"
    by_id = bot.parse_command("delete 7")
    assert by_id.kind == "delete" and by_id.contact_id == 7


def test_parse_unknown():
    assert bot.parse_command("xyzzy").kind == "error"


def test_handle_message_full_flow(db):
    phone = "5491122334455"

    reply = bot.handle_message(db, phone, "add Maria 25/05")
    assert "Maria" in reply and "25/05" in reply

    listing = bot.handle_message(db, phone, "list")
    assert "Maria" in listing

    deleted = bot.handle_message(db, phone, "delete Maria")
    assert "Maria" in deleted

    empty = bot.handle_message(db, phone, "list")
    assert "Todavía no" in empty


def test_handle_message_is_per_user(db):
    bot.handle_message(db, "111", "add Ana 01/01")
    other = bot.handle_message(db, "222", "list")
    assert "Ana" not in other  # users don't see each other's contacts


@pytest.mark.parametrize("command,kind", [
    ("agregar María 25/05", "add"),
    ("lista", "list"),
    ("borrar María", "delete"),
    ("ayuda", "help"),
])
def test_spanish_commands(command, kind):
    assert bot.parse_command(command).kind == kind


def test_spanish_help_and_recovery_copy(db):
    help_text = bot.handle_message(db, "525500001111", "hola")
    assert "Es tu Cumple" in help_text
    for command in ["agregar", "lista", "borrar", "zona", "ayuda"]:
        assert f"*{command}*" in help_text
    assert "zona America/Mexico_City" in help_text
    assert "America/New_York" in help_text
    assert "Escribe *ayuda*" in bot.handle_message(db, "525500001111", "???")
    assert "Usa DD/MM" in bot.handle_message(db, "525500001111", "agregar María 99/99")
    assert "tienes" in bot.handle_message(db, "525500001111", "lista")


def test_user_can_view_and_change_their_timezone(db, monkeypatch):
    monkeypatch.setattr(config, "APP_TIMEZONE", "America/Bogota")
    phone = "111"
    assert "America/Bogota" in bot.handle_message(db, phone, "zona")
    assert crud.get_or_create_user_by_phone(db, phone).timezone == "America/Bogota"

    reply = bot.handle_message(db, phone, "ZONA America/Mexico_City")
    assert reply == "Guardé tu zona horaria como *America/Mexico_City*."
    db.expire_all()
    assert bot.handle_message(db, phone, "zona") == "Tu zona horaria es *America/Mexico_City*."
    assert "America/Bogota" in bot.handle_message(db, "222", "zona")


@pytest.mark.parametrize("zone", ["Mars/Olympus_Mons", "America/New_York extra", "../UTC", "localtime"])
def test_invalid_timezone_command_preserves_saved_zone(db, zone):
    phone = "111"
    bot.handle_message(db, phone, "zona America/New_York")

    reply = bot.handle_message(db, phone, f"zona {zone}")
    assert reply == "No reconozco esa zona horaria. Prueba *zona America/Mexico_City*."
    assert crud.get_or_create_user_by_phone(db, phone).timezone == "America/New_York"


@pytest.mark.parametrize(
    "retry",
    [
        "agregar María 25/05",
        "agregar maría 25/05",
        "agregar MARÍA 25/05",
        "agregar María 26/05",
    ],
)
def test_duplicate_contact_replies_with_saved_birthday(db, retry):
    phone = "111"
    assert bot.handle_message(db, phone, "agregar María 25/05") == "✅ Guardado: María — 25/05"

    reply = bot.handle_message(db, phone, retry)
    assert "Ya tienes guardado el cumpleaños de María (25/05)." in reply
    assert "✅ Guardado:" not in reply

    user = crud.get_or_create_user_by_phone(db, phone)
    contacts = crud.list_contacts(db, user.id)
    assert [(c.name, c.birth_day, c.birth_month, c.birth_year) for c in contacts] == [
        ("María", 25, 5, None)
    ]


def test_english_add_alias_reports_duplicate_with_stored_year(db):
    phone = "111"
    bot.handle_message(db, phone, "agregar María 25/05/1990")

    assert "María (25/05/1990)" in bot.handle_message(db, phone, "add MARÍA 26/05/1991")
    assert "María — 25/05/1990" in bot.handle_message(db, phone, "list")
    assert bot.handle_message(db, phone, "delete María") == "🗑️ Eliminado: María"
    assert bot.handle_message(db, phone, "add María 26/05") == "✅ Guardado: María — 26/05"
    assert bot.handle_message(db, phone, "help") == bot.HELP_TEXT


def test_distinct_names_and_different_users_can_save_birthdays(db):
    bot.handle_message(db, "111", "agregar María 25/05")
    assert bot.handle_message(db, "111", "agregar Ana 01/01") == "✅ Guardado: Ana — 01/01"
    assert bot.handle_message(db, "222", "agregar María 26/05") == "✅ Guardado: María — 26/05"

    for phone, names in [("111", ["Ana", "María"]), ("222", ["María"])]:
        user = crud.get_or_create_user_by_phone(db, phone)
        assert [c.name for c in crud.list_contacts(db, user.id)] == names
