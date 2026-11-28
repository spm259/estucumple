from datetime import UTC, date, datetime
from unittest.mock import Mock

import pytest
from sqlalchemy.orm import sessionmaker

from backend import config, crud, schemas, scheduler, whatsapp


@pytest.fixture
def reminder_job(db, monkeypatch):
    clock = Mock()
    send = Mock()
    monkeypatch.setattr(scheduler, "datetime", clock)
    monkeypatch.setattr(scheduler, "SessionLocal", sessionmaker(bind=db.get_bind()))
    monkeypatch.setattr(whatsapp, "send_template", send)
    monkeypatch.setattr(config, "ENABLE_REMINDERS", True)
    monkeypatch.setattr(config, "APP_TIMEZONE", "America/Argentina/Buenos_Aires")
    monkeypatch.setattr(config, "REMINDER_HOUR", 9)

    def run_at(instant):
        clock.now.return_value = datetime.fromisoformat(instant)
        return scheduler.send_birthday_reminders()

    return run_at, send


def save_birthday(db, phone, zone, *, month=1, day=1, name="Ana"):
    user = crud.get_or_create_user_by_phone(db, phone)
    user.timezone = zone
    crud.create_contact(
        db, user.id, schemas.ContactCreate(name=name, birth_month=month, birth_day=day)
    )
    return user.id


@pytest.mark.parametrize(
    "hour, instants",
    [
        (9, ("2026-01-01T12:00Z", "2026-01-01T12:15Z", "2026-01-01T14:00Z")),
        (0, ("2026-01-01T03:00Z", "2026-01-01T03:15Z", "2026-01-01T05:00Z")),
    ],
)
def test_reminders_use_each_users_local_hour_and_dedupe(
    db, monkeypatch, reminder_job, hour, instants
):
    run_at, send = reminder_job
    monkeypatch.setattr(config, "REMINDER_HOUR", hour)
    buenos_aires = save_birthday(db, "111", "America/Argentina/Buenos_Aires")
    save_birthday(db, "111", "America/Argentina/Buenos_Aires", name="María")
    new_york = save_birthday(db, "222", "America/New_York")
    save_birthday(db, "222", "America/New_York", month=12, day=31, name="Luis")

    first, repeat, second = instants
    assert run_at(first) == 1
    assert send.call_args.kwargs["to"] == "111"
    assert send.call_args.kwargs["body_params"] == ["Ana, María"]
    assert run_at(repeat) == 0
    assert run_at(second) == 1
    assert send.call_args.kwargs["to"] == "222"
    assert send.call_args.kwargs["body_params"] == ["Ana"]
    assert run_at(second) == 0
    assert send.call_count == 2
    assert crud.already_reminded(db, buenos_aires, date(2026, 1, 1))
    assert crud.already_reminded(db, new_york, date(2026, 1, 1))
    assert not crud.already_reminded(db, new_york, date(2025, 12, 31))


def test_same_instant_can_send_for_two_different_local_dates(db, reminder_job):
    run_at, send = reminder_job
    honolulu = save_birthday(db, "111", "Pacific/Honolulu", month=12, day=31, name="Ana")
    kiritimati = save_birthday(db, "222", "Pacific/Kiritimati", name="María")

    assert run_at("2025-12-31T19:00Z") == 2
    assert {call.kwargs["to"]: call.kwargs["body_params"] for call in send.call_args_list} == {
        "111": ["Ana"],
        "222": ["María"],
    }
    assert crud.already_reminded(db, honolulu, date(2025, 12, 31))
    assert crud.already_reminded(db, kiritimati, date(2026, 1, 1))


@pytest.mark.parametrize("stored_zone", ["", "Mars/Olympus_Mons"])
def test_invalid_stored_timezone_uses_app_default(
    db, monkeypatch, reminder_job, caplog, stored_zone
):
    run_at, send = reminder_job
    monkeypatch.setattr(config, "APP_TIMEZONE", "America/Mexico_City")
    user_id = save_birthday(db, "111", stored_zone)
    save_birthday(db, "222", "America/Mexico_City")

    assert run_at("2026-01-01T15:00Z") == 2
    assert {call.kwargs["to"] for call in send.call_args_list} == {"111", "222"}
    assert f"Invalid timezone for user {user_id}, using APP_TIMEZONE" in caplog.text


def test_scheduler_tick_reaches_quarter_hour_timezones(db, reminder_job, monkeypatch):
    run_at, send = reminder_job
    save_birthday(db, "111", "Asia/Kathmandu")
    background_scheduler = Mock()
    monkeypatch.setattr(scheduler, "BackgroundScheduler", Mock(return_value=background_scheduler))

    scheduler.start_scheduler()

    job, trigger = background_scheduler.add_job.call_args.args
    assert job is scheduler.send_birthday_reminders
    before_local_hour = datetime(2026, 1, 1, 3, 14, tzinfo=UTC)
    next_tick = trigger.get_next_fire_time(None, before_local_hour)
    assert next_tick == datetime(2026, 1, 1, 3, 15, tzinfo=UTC)
    assert run_at(before_local_hour.isoformat()) == 0
    assert run_at(next_tick.isoformat()) == 1
    assert send.call_args.kwargs["to"] == "111"


def test_disabled_reminders_do_not_send(db, monkeypatch, reminder_job):
    run_at, send = reminder_job
    save_birthday(db, "111", "America/Argentina/Buenos_Aires")
    monkeypatch.setattr(config, "ENABLE_REMINDERS", False)

    assert run_at("2026-01-01T12:00Z") == 0
    send.assert_not_called()
