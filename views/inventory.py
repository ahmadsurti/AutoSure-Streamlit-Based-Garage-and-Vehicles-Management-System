"""Inventory: parts, stock adjustments, low stock, purchase orders. Technicians get a read-only view."""

import pandas as pd
import streamlit as st

import config
from database.connection import get_session
from database.models import PurchaseOrderStatus
from services.inventory_service import GST_RATES, InventoryService
from services.permissions import has_permission
from utils.ui import money, plural, require_page, show_result, show_unexpected_error

user = require_page("inventory")
can_manage = has_permission(user["role"], "inventory")  # edit stock, prices; see cost prices

CATEGORIES = config.app_config.INVENTORY_CATEGORIES


def pct(rate) -> str:
    return f"{float(rate) * 100:g}%"


def manage_part(svc: InventoryService, part) -> None:
    st.subheader(f"{part.sku} · {part.name}")
    cols = st.columns(4)
    cols[0].metric("In stock", part.stock_quantity, help=f"Reorder at {part.reorder_level}")
    cols[1].metric("Selling price", money(part.selling_price))
    cols[2].metric("Cost price", money(part.cost_price) if part.cost_price else "-")
    cols[3].metric("Location", part.location or "-")

    stock_col, edit_col = st.columns(2)
    with stock_col, st.form(f"stock_{part.id}", clear_on_submit=True):
        st.markdown("**Adjust stock**")
        qty = st.number_input("Units (+ received / − removed)", value=0, step=1)
        reason = st.text_input("Reason", placeholder="Supplier delivery, damaged, stock count…")
        if st.form_submit_button("Apply"):
            updated, msg = svc.adjust_stock(part.id, int(qty), reason)
            if show_result(updated, msg):
                st.rerun()

    with edit_col, st.form(f"edit_{part.id}"):
        st.markdown("**Edit details**")
        name = st.text_input("Name", value=part.name)
        price = st.number_input("Selling price", min_value=0.0, value=float(part.selling_price))
        cost = st.number_input("Cost price", min_value=0.0, value=float(part.cost_price or 0))
        reorder = st.number_input("Reorder level", min_value=0, value=part.reorder_level)
        location = st.text_input("Location", value=part.location or "")
        c1, c2 = st.columns(2)
        hsn = c1.text_input("HSN code", value=part.hsn_code or "", max_chars=8)
        gst = c2.selectbox(
            "GST rate", GST_RATES, index=GST_RATES.index(part.gst_rate), format_func=pct
        )
        if st.form_submit_button("Save"):
            updated, msg = svc.update(
                part.id, name=name, selling_price=price, cost_price=cost or None,
                reorder_level=reorder, location=location, hsn_code=hsn, gst_rate=gst,
            )  # fmt: skip
            if show_result(updated, msg):
                st.rerun()

    if st.button("🗑️ Remove part", key=f"remove_{part.id}"):
        ok, msg = svc.delete(part.id)
        if show_result(ok, msg):
            st.rerun()


def add_part_form(svc: InventoryService) -> None:
    with st.form("new_part", clear_on_submit=True):
        left, right = st.columns(2)
        name = left.text_input("Name *")
        category = left.selectbox("Category *", CATEGORIES)
        sku = left.text_input("SKU", placeholder="Leave empty to generate (e.g. BRK-004)")
        price = right.number_input("Selling price *", min_value=0.0, value=None, placeholder="₹")
        cost = right.number_input("Cost price", min_value=0.0, value=None, placeholder="₹")
        stock = right.number_input("Opening stock", min_value=0, value=0)
        reorder = right.number_input(
            "Reorder level", min_value=0, value=config.app_config.DEFAULT_REORDER_LEVEL,
            help="A low-stock alert appears when stock drops to this level",
        )  # fmt: skip
        location = left.text_input("Location", placeholder="Shelf A-1")
        hsn = left.text_input("HSN code", max_chars=8, placeholder="8708 for vehicle parts")
        gst = right.selectbox(
            "GST rate",
            GST_RATES,
            index=GST_RATES.index(config.app_config.TAX_RATE),
            format_func=pct,
        )
        supplier = st.text_input("Supplier")
        description = st.text_area("Description")
        if st.form_submit_button("Add part", type="primary"):
            part, msg = svc.create(
                name=name, selling_price=price, sku=sku, category=category, cost_price=cost,
                stock_quantity=int(stock), reorder_level=int(reorder), location=location,
                supplier=supplier, description=description, hsn_code=hsn, gst_rate=gst,
            )  # fmt: skip
            show_result(part, msg)


def purchase_orders(svc: InventoryService) -> None:
    """Order low-stock parts from suppliers, and receive deliveries into stock."""
    suggestions = svc.reorder_suggestions()
    if suggestions:
        st.markdown("**Suggested orders** (low-stock parts, refilled to twice the reorder level)")
    for supplier, items in suggestions.items():
        with st.expander(f"🛒 {supplier} · {len(items)} parts"):
            edited = st.data_editor(
                pd.DataFrame(
                    {
                        "part_id": p.id,
                        "Part": f"{p.sku} · {p.name}",
                        "In stock": p.stock_quantity,
                        "Order qty": q,
                    }
                    for p, q in items
                ),
                hide_index=True,
                disabled=["part_id", "Part", "In stock"],
                column_config={"part_id": None},  # hidden
                key=f"po_editor_{supplier}",
            )
            if st.button("Create purchase order", key=f"po_create_{supplier}"):
                lines = [
                    (int(pid), int(qty or 0))
                    for pid, qty in zip(edited["part_id"], edited["Order qty"], strict=True)
                ]
                po, msg = svc.create_purchase_order(supplier, lines, created_by=user["id"])
                if show_result(po, msg):
                    st.rerun()

    st.markdown("**Purchase orders**")
    orders = svc.purchase_orders()
    if not orders:
        st.caption("None yet.")
    for po in orders:
        icon = {"ordered": "🚚", "received": "✅", "cancelled": "❌"}[po.status]
        with st.expander(
            f"{icon} {po.po_number} · {po.supplier} · {po.status} · {money(po.total)}"
        ):
            st.code(svc.purchase_order_text(po), language=None)
            if po.status == PurchaseOrderStatus.ORDERED:
                c1, c2 = st.columns(2)
                if c1.button("📦 Mark as received", key=f"po_recv_{po.id}", type="primary"):
                    ok, msg = svc.receive_purchase_order(po.id)
                    if show_result(ok, msg):
                        st.rerun()
                if c2.button("Cancel order", key=f"po_cancel_{po.id}"):
                    ok, msg = svc.cancel_purchase_order(po.id)
                    if show_result(ok, msg):
                        st.rerun()


st.title("📦 Inventory")
try:
    with get_session() as db:
        svc = InventoryService(db)
        low_stock = svc.get_low_stock()
        if low_stock:
            st.warning(f"⚠️ {plural(len(low_stock), 'part')} at or below the reorder level.")

        names = ["📋 Parts", "⚠️ Low stock"] + (
            ["🛒 Purchase orders", "➕ Add part", "📊 Value"] if can_manage else []
        )
        tabs = st.tabs(names)

        with tabs[0]:
            search_col, cat_col = st.columns([3, 1])
            query = search_col.text_input("Search by SKU, name or category")
            category = cat_col.selectbox("Category", ["All", *svc.get_categories()])
            parts = svc.search(query) if query else svc.get_all(limit=1000)
            if category != "All":
                parts = [p for p in parts if p.category == category]
            if not parts:
                st.info("No parts found.")
            else:
                table = pd.DataFrame(
                    {
                        "SKU": p.sku,
                        "Name": p.name,
                        "Category": p.category or "-",
                        "Stock": p.stock_quantity,
                        "Status": "⚠️ Low" if p.is_low_stock else "✅ OK",
                        "Price": money(p.selling_price),
                        "GST": pct(p.gst_rate),
                        "Location": p.location or "-",
                    }
                    for p in parts
                )
                if can_manage:
                    st.caption("Click a row to adjust stock or edit the part.")
                picked = st.dataframe(
                    table, hide_index=True, use_container_width=True,
                    on_select="rerun" if can_manage else "ignore", selection_mode="single-row",
                )  # fmt: skip
                if can_manage and picked.selection.rows:
                    st.divider()
                    manage_part(svc, parts[picked.selection.rows[0]])

        with tabs[1]:
            if not low_stock:
                st.success("✅ All stock levels are healthy.")
            else:
                st.dataframe(
                    pd.DataFrame(
                        {
                            "SKU": p.sku,
                            "Name": p.name,
                            "In stock": p.stock_quantity,
                            "Reorder level": p.reorder_level,
                            "Order at least": max(p.reorder_level - p.stock_quantity, 1),
                            "Supplier": p.supplier or "-",
                        }
                        for p in low_stock
                    ),
                    hide_index=True,
                    use_container_width=True,
                )

        if can_manage:
            with tabs[2]:
                purchase_orders(svc)
            with tabs[3]:
                add_part_form(svc)
            with tabs[4]:
                value = svc.get_inventory_value()
                cols = st.columns(4)
                cols[0].metric("Parts", value["total_parts"])
                cols[1].metric("Units", value["total_units"])
                cols[2].metric("At cost", money(value["cost_value"]))
                cols[3].metric("At retail", money(value["retail_value"]))
                st.metric("Potential margin", money(value["potential_profit"]))
                by_category = pd.DataFrame(
                    {
                        "Category": p.category or "Uncategorised",
                        "Value": float(p.selling_price) * p.stock_quantity,
                    }
                    for p in svc.get_all(limit=10_000)
                )
                if not by_category.empty:
                    st.bar_chart(by_category.groupby("Category").sum(), y="Value")
except Exception as exc:
    show_unexpected_error(exc)
