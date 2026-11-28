"""Send WhatsApp birthday reminders during each user's local reminder hour."""
import logging
from collections import defaultdict
from datetime import UTC, date, datetime

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from . import config, crud, models, whatsapp
from .database import SessionLocal

logger = logging.getLogger(__name__)


def send_birthday_reminders() -> int:
    """Send reminders due now and return the number of users notified."""
    if not config.ENABLE_REMINDERS:
        return 0

    now = datetime.now(UTC)
    db = SessionLocal()
    notified = 0
    try:
        due_by_date: dict[date, dict[int, models.User]] = defaultdict(dict)
        for user in crud.users_with_contacts(db):
            local_now = now.astimezone(crud.get_user_timezone(user))
            if local_now.hour == config.REMINDER_HOUR:
                due_by_date[local_now.date()][user.id] = user

        for today, users in due_by_date.items():
            birthdays: dict[int, list[str]] = defaultdict(list)
            for contact in crud.contacts_with_birthday_today(db, today.month, today.day):
                if contact.user_id in users:
                    birthdays[contact.user_id].append(contact.name)

            for user_id, names in birthdays.items():
                if crud.already_reminded(db, user_id, today):
                    continue
                try:
                    whatsapp.send_template(
                        to=users[user_id].phone_number,
                        template_name=config.REMINDER_TEMPLATE_NAME,
                        body_params=[", ".join(names)],
                        lang=config.REMINDER_TEMPLATE_LANG,
                    )
                except Exception:  # noqa: BLE001 - keep going for other users
                    logger.exception("Failed to send reminder to user %s", user_id)
                    continue
                crud.mark_reminded(db, user_id, today)
                notified += 1
    finally:
        db.close()

    logger.info("Birthday reminders sent to %d user(s)", notified)
    return notified


def start_scheduler() -> BackgroundScheduler:
    scheduler = BackgroundScheduler(timezone=UTC)
    scheduler.add_job(
        send_birthday_reminders,
        CronTrigger(minute="*/15", timezone=UTC),
        id="daily_birthday_reminders",
        replace_existing=True,
    )
    scheduler.start()
    logger.info(
        "Scheduler started: checks every 15 minutes for local hour %02d:00",
        config.REMINDER_HOUR,
    )
    return scheduler


if __name__ == "__main__":
    # Manual one-shot run for testing without waiting for the cron time.
    logging.basicConfig(level=logging.INFO)
    from .database import Base, engine

    Base.metadata.create_all(bind=engine)
    count = send_birthday_reminders()
    print(f"Sent reminders to {count} user(s).")
