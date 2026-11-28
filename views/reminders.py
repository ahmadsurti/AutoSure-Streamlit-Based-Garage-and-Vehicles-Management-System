"""Service reminders: who is due, one-click WhatsApp, and a log of who was contacted."""

from datetime import date

import pandas as pd
import streamlit as st

import config
from database.connection import get_session
from database.models import ReminderChannel
from services.reminder_service import DueVehicle, ReminderService
from utils.ui import PAGES, require_page, show_result, show_unexpected_error

user = require_page("reminders")
WINDOW = config.app_config.REMINDER_WINDOW_DAYS


def due_label(item: DueVehicle) -> str:
    if item.km_due:
        return "🔴 km reached"
    if item.days_left is None:
        return "-"
    if item.days_left < 0:
        return f"🔴 {-item.days_left} days overdue"
    if item.days_left == 0:
        return "🟠 due today"
    return f"🟡 in {item.days_left} days"


def reminder_panel(svc: ReminderService, item: DueVehicle) -> None:
    vehicle, customer = item.vehicle, item.vehicle.customer
    st.subheader(
        f"{customer.name} · {vehicle.display_name} ({vehicle.license_plate or 'no plate'})"
    )
    left, right = st.columns(2)
    left.markdown(
        f"**Phone:** {customer.phone or '-'}  \n"
        f"**Last service:** {vehicle.last_service_date or '-'}  \n"
        f"**Next service:** {vehicle.next_service_date or '-'}"
        + (f" or {vehicle.next_service_km:,} km" if vehicle.next_service_km else "")
    )
    right.markdown(
        f"**Odometer (last seen):** {f'{vehicle.current_mileage:,} km' if vehicle.current_mileage else '-'}  \n"
        + (
            f"**Last reminded:** {item.last_reminder.sent_at:%d %b %Y} by {item.last_reminder.channel}"
            if item.last_reminder
            else "**Last reminded:** never"
        )
    )

    text = st.text_area("Message", value=svc.message(vehicle), key=f"msg_{vehicle.id}", height=110)
    link = svc.whatsapp_link(vehicle, text)
    c1, c2, c3, c4 = st.columns(4)
    if link:
        c1.link_button("💬 Open WhatsApp", link, use_container_width=True)
    else:
        c1.caption("No mobile number on file. Add one on the Customers page.")
    if c2.button("✅ Mark as sent", key=f"sent_{vehicle.id}", use_container_width=True):
        _, msg = svc.log_sent(vehicle.id, ReminderChannel.WHATSAPP, user["id"])
        show_result(True, msg)
        st.rerun()
    if c3.button("😴 Snooze 7 days", key=f"snooze_{vehicle.id}", use_container_width=True):
        ok, msg = svc.snooze(vehicle.id, 7)
        if show_result(ok, msg):
            st.rerun()
    if c4.button("🔕 Stop reminders", key=f"optout_{vehicle.id}", use_container_width=True):
        ok, msg = svc.set_opt_out(vehicle.id, True)
        if show_result(ok, msg):
            st.rerun()

    with (
        st.expander("📞 Reached them another way?"),
        st.form(f"other_{vehicle.id}", clear_on_submit=True),
    ):
        channel = st.selectbox(
            "How", [ReminderChannel.CALL, ReminderChannel.SMS], format_func=str.upper
        )
        note = st.text_input("Note", placeholder="Booked for Saturday 10am / call back next week…")
        if st.form_submit_button("Log it"):
            ok, msg = svc.log_sent(vehicle.id, channel, user["id"], note)
            if show_result(ok, msg):
                st.rerun()
    st.page_link(PAGES["service_orders"]["file"], label="Book a work order", icon="🔧")


def due_table(items: list[DueVehicle], key: str) -> DueVehicle | None:
    table = pd.DataFrame(
        {
            "Customer": i.vehicle.customer.name,
            "Phone": i.vehicle.customer.phone or "-",
            "Vehicle": i.vehicle.display_name,
            "Plate": i.vehicle.license_plate or "-",
            "Due": i.due_date,
            "Status": due_label(i),
            "Last reminded": f"{i.last_reminder.sent_at:%d %b}" if i.last_reminder else "never",
        }
        for i in items
    )
    picked = st.dataframe(
        table, hide_index=True, use_container_width=True,
        on_select="rerun", selection_mode="single-row", key=key,
    )  # fmt: skip
    return items[picked.selection.rows[0]] if picked.selection.rows else None


st.title("🔔 Service Reminders")
st.caption(
    "Vehicles due for service. Open WhatsApp with the message ready, send it, then mark it as sent "
    "so the team knows who has been contacted."
)
try:
    with get_session() as db:
        svc = ReminderService(db)
        due_now = svc.due()
        upcoming = [
            i
            for i in svc.due(within_days=30)
            if i.vehicle.id not in {d.vehicle.id for d in due_now}
        ]

        cols = st.columns(3)
        cols[0].metric("Overdue", sum(i.overdue for i in due_now))
        cols[1].metric(f"Due within {WINDOW} days", sum(not i.overdue for i in due_now))
        cols[2].metric("Coming up (30 days)", len(upcoming))

        now_tab, later_tab = st.tabs(
            [f"🔴 Due now ({len(due_now)})", f"🗓️ Next 30 days ({len(upcoming)})"]
        )
        with now_tab:
            if not due_now:
                st.success(f"✅ Nobody is due in the next {WINDOW} days.")
            elif picked := due_table(due_now, "due_now"):
                st.divider()
                reminder_panel(svc, picked)
        with later_tab:
            if not upcoming:
                st.info("Nothing else due in the next 30 days.")
            elif picked := due_table(upcoming, "upcoming"):
                st.divider()
                reminder_panel(svc, picked)
        st.caption(f"Today is {date.today():%d %b %Y}. Snoozed and opted-out vehicles are hidden.")
except Exception as exc:
    show_unexpected_error(exc)
