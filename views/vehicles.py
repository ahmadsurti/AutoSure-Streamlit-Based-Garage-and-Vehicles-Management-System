"""Vehicles: list, search, register, edit."""

from datetime import date

import pandas as pd
import streamlit as st

from database.connection import get_session
from services.customer_service import CustomerService
from services.permissions import has_permission
from services.reminder_service import ReminderService
from services.vehicle_service import VehicleService
from utils.ui import (
    money,
    require_page,
    show_result,
    show_unexpected_error,
    status_label,
)

user = require_page("vehicles")
can_delete = has_permission(user["role"], "delete")


def vehicle_form(key: str, customers: list, vehicle=None) -> dict | None:
    """Render a vehicle form. Returns the entered fields when submitted."""
    owner_ids = [c.id for c in customers]
    names = {c.id: f"{c.name} · {c.phone or 'no phone'}" for c in customers}
    with st.form(key, clear_on_submit=vehicle is None):
        left, right = st.columns(2)
        owner = left.selectbox(
            "Owner *",
            owner_ids,
            index=owner_ids.index(vehicle.customer_id)
            if vehicle and vehicle.customer_id in owner_ids
            else 0,
            format_func=names.get,
        )
        make = left.text_input(
            "Make *", value=vehicle.make if vehicle else "", placeholder="Maruti Suzuki"
        )
        model = left.text_input(
            "Model *", value=vehicle.model if vehicle else "", placeholder="Swift"
        )
        year = left.number_input(
            "Year", min_value=1900, max_value=date.today().year + 1,
            value=vehicle.year if vehicle and vehicle.year else None, placeholder="optional",
        )  # fmt: skip
        plate = right.text_input(
            "License plate",
            value=(vehicle.license_plate or "") if vehicle else "",
            placeholder="GJ-01-AB-1234",
        )
        vin = right.text_input(
            "VIN", value=(vehicle.vin or "") if vehicle else "", max_chars=17,
            help="17-character Vehicle Identification Number, printed on the chassis and RC book",
        )  # fmt: skip
        color = right.text_input("Color", value=(vehicle.color or "") if vehicle else "")
        mileage = right.number_input(
            "Odometer (km)", min_value=0,
            value=vehicle.current_mileage if vehicle and vehicle.current_mileage else None, placeholder="optional",
        )  # fmt: skip
        notes = st.text_area("Notes", value=(vehicle.notes or "") if vehicle else "")
        if st.form_submit_button("Save" if vehicle else "Register vehicle", type="primary"):
            return {
                "customer_id": owner,
                "make": make,
                "model": model,
                "year": year,
                "license_plate": plate,
                "vin": vin,
                "color": color,
                "current_mileage": mileage,
                "notes": notes,
            }
    return None


def service_schedule(db, vehicle) -> None:
    """Next-service plan, reminder settings and reminder history for one vehicle."""
    reminders = ReminderService(db)
    st.markdown("**Service schedule**")
    cols = st.columns(3)
    cols[0].metric(
        "Last service",
        f"{vehicle.last_service_date:%d %b %Y}" if vehicle.last_service_date else "-",
    )
    cols[1].metric(
        "Next service",
        f"{vehicle.next_service_date:%d %b %Y}" if vehicle.next_service_date else "-",
    )
    cols[2].metric("…or at", f"{vehicle.next_service_km:,} km" if vehicle.next_service_km else "-")
    if vehicle.reminders_opt_out:
        st.caption("🔕 Reminders are off for this vehicle.")

    with st.expander("🗓️ Change schedule / reminders"):
        with st.form(f"schedule_{vehicle.id}"):
            c1, c2 = st.columns(2)
            next_date = c1.date_input("Next service date", value=vehicle.next_service_date)
            next_km = c2.number_input(
                "Next service at (km)",
                min_value=0,
                value=vehicle.next_service_km,
                placeholder="optional",
            )
            opt_out = st.toggle(
                "Customer doesn't want reminders", value=bool(vehicle.reminders_opt_out)
            )
            if st.form_submit_button("Save schedule"):
                updated, msg = reminders.set_schedule(
                    vehicle.id, next_date, int(next_km) if next_km is not None else None
                )
                if updated and opt_out != bool(vehicle.reminders_opt_out):
                    reminders.set_opt_out(vehicle.id, opt_out)
                if show_result(updated, msg):
                    st.rerun()
        if vehicle.reminders:
            st.markdown("**Reminders sent**")
            for r in vehicle.reminders[:10]:
                who = r.sender.full_name if r.sender else "-"
                note = f": {r.note}" if r.note else ""
                st.markdown(f"- {r.sent_at:%d %b %Y} · {r.channel} · {who}{note}")


def show_vehicle(svc: VehicleService, vehicle, customers: list) -> None:
    st.subheader(f"{vehicle.display_name} · {vehicle.license_plate or 'no plate'}")
    left, mid, right = st.columns(3)
    left.markdown(f"**Owner:** {vehicle.customer.name if vehicle.customer else '-'}")
    mid.markdown(f"**VIN:** {vehicle.vin or '-'}  \n**Color:** {vehicle.color or '-'}")
    right.markdown(
        f"**Odometer:** {f'{vehicle.current_mileage:,} km' if vehicle.current_mileage else '-'}"
    )
    if vehicle.notes:
        st.markdown(f"**Notes:** {vehicle.notes}")

    service_schedule(svc.db, vehicle)

    history = svc.get_service_history(vehicle.id)
    st.markdown("**Service history**" if history else "_No service history yet._")
    for order in history[:10]:
        st.markdown(
            f"- {order.created_at:%d %b %Y} · {order.order_number} · {status_label(order.status)} · {money(order.total_amount)}"
        )

    with st.expander("✏️ Edit vehicle"):
        if (data := vehicle_form(f"edit_{vehicle.id}", customers, vehicle)) is not None:
            updated, msg = svc.update(vehicle.id, **data)
            if show_result(updated, msg):
                st.rerun()
    if can_delete and st.button("🗑️ Delete vehicle", key=f"delete_{vehicle.id}"):
        ok, msg = svc.delete(vehicle.id)
        if show_result(ok, msg):
            st.rerun()


st.title("🚗 Vehicles")
try:
    with get_session() as db:
        svc = VehicleService(db)
        customers = CustomerService(db).get_all(limit=1000)
        list_tab, add_tab = st.tabs(["📋 Vehicles", "➕ Register vehicle"])

        with list_tab:
            query = st.text_input("Search by plate, VIN, make or model", placeholder="GJ01AB…")
            vehicles = svc.search(query) if query else svc.get_all(limit=500)
            if not vehicles:
                st.info("No vehicles found.")
            else:
                table = pd.DataFrame(
                    {
                        "Vehicle": v.display_name,
                        "Plate": v.license_plate or "-",
                        "Owner": v.customer.name if v.customer else "-",
                        "Color": v.color or "-",
                        "Odometer (km)": v.current_mileage,
                    }
                    for v in vehicles
                )
                st.caption("Click a row to see details and service history.")
                picked = st.dataframe(
                    table, hide_index=True, use_container_width=True,
                    on_select="rerun", selection_mode="single-row",
                )  # fmt: skip
                if picked.selection.rows:
                    st.divider()
                    show_vehicle(svc, vehicles[picked.selection.rows[0]], customers)

        with add_tab:
            if not customers:
                st.warning("Add a customer first.")
            elif (data := vehicle_form("new_vehicle", customers)) is not None:
                created, msg = svc.create(**data)
                show_result(created, msg)
except Exception as exc:
    show_unexpected_error(exc)
