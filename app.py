import os
import sqlite3
import pandas as pd
import streamlit as st

st.set_page_config(page_title="MRP Demand Planner Workbench", layout="wide")

SQLITE_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "aol_db_final.db")

def get_connection():
    if not os.path.exists(SQLITE_DB_PATH):
        st.error(
            f"SQLite database file not found at `{SQLITE_DB_PATH}`. "
            "Ensure `aol_db_final.db` is placed in the same directory as this script."
        )
        st.stop()
    try:
        conn = sqlite3.connect(SQLITE_DB_PATH)
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn
    except sqlite3.Error as e:
        st.error(f"Cannot connect to SQLite (`{SQLITE_DB_PATH}`): {e}")
        st.stop()

def fetch_df(query: str, params=None) -> pd.DataFrame:
    conn = get_connection()
    try:
        df = pd.read_sql_query(query, conn, params=params or ())
        for col in ["Demand Week", "Version Week"]:
            if col in df.columns and not df.empty:
                df[col] = pd.to_datetime(df[col]).dt.date
        return df
    except (sqlite3.Error, pd.errors.DatabaseError) as e:
        st.error(f"Database query error: {e}")
        return pd.DataFrame()
    finally:
        conn.close()

JOINED_SQL = """
    SELECT
        cp.scheduler_name AS "Scheduler Desk",
        f.comp_item_id AS "Component ID",
        c.commodity AS "Commodity",
        c.cfg AS "Specification",
        COALESCE(tags.spec_tags, '') AS "Spec Tags",
        p.product_name AS "Product Name",
        f.product_id AS "Product ID",
        cp.supply_chain_type AS "Strategy",
        f.channel_id AS "Channel",
        cc.ccn AS "CCN",
        cm.lead_time AS "Lead Time (Days)",
        f.dmnd_week_strt_date AS "Demand Week",
        f.vrsn_week_strt_date AS "Version Week",
        f.mrp_fcst_qty AS "Forecast Qty"
    FROM forecast f
    JOIN component c ON f.comp_item_id = c.comp_item_id
    JOIN commodity cm ON c.commodity = cm.commodity
    JOIN product p ON f.product_id = p.product_id
    JOIN version v ON f.vrsn_week_strt_date = v.vrsn_week_strt_date
    JOIN component_channel cc
        ON f.comp_item_id = cc.comp_item_id AND f.channel_id = cc.channel_id
    JOIN component_product cp
        ON f.comp_item_id = cp.comp_item_id AND f.product_id = cp.product_id
    LEFT JOIN (
        SELECT comp_item_id, GROUP_CONCAT(itm_desc, ', ') AS spec_tags
        FROM (
            SELECT comp_item_id, itm_desc
            FROM component_description
            ORDER BY itm_desc
        )
        GROUP BY comp_item_id
    ) tags ON f.comp_item_id = tags.comp_item_id
    ORDER BY f.comp_item_id ASC, f.product_id ASC
"""

def init_session_state(force_reload: bool = False):
    if force_reload or "forecast_df" not in st.session_state:
        st.session_state["forecast_df"] = fetch_df(JOINED_SQL)
        st.session_state["comps_df"] = fetch_df(
            """
            SELECT c.comp_item_id, c.commodity, cm.lead_time, c.cfg
            FROM component c JOIN commodity cm ON c.commodity = cm.commodity
            ORDER BY c.comp_item_id
            """
        )
        st.session_state["prods_df"] = fetch_df("SELECT product_id, product_name FROM product ORDER BY product_id")
        st.session_state["comms_df"] = fetch_df("SELECT commodity, lead_time FROM commodity ORDER BY commodity")
        st.session_state["session_edits"] = 0

init_session_state()

df = st.session_state["forecast_df"]
existing_comps = st.session_state["comps_df"]
existing_prods = st.session_state["prods_df"]
existing_comms = st.session_state["comms_df"]

header_left, header_right = st.columns([3, 2])
with header_left:
    st.title("MRP Demand Planner")
    st.caption(
        "Final Project Database Technology - "
        "LH01 Group 3."
    )

with header_right:
    desks = ["All Scheduler Desks"] + (sorted(df["Scheduler Desk"].unique().tolist()) if not df.empty else [])
    active_desk = st.selectbox(
        "Active Scheduler Desk",
        desks,
        help="Scope the entire workbench to a specific product planning desk.",
    )
    if st.session_state["session_edits"] > 0:
        r_col1, r_col2 = st.columns([2, 1])
        r_col1.caption(f"🧪 Sandbox mode: **{st.session_state['session_edits']}** local change(s) active.")
        if r_col2.button("Reset Sandbox", use_container_width=True):
            init_session_state(force_reload=True)
            st.rerun()

with st.expander("ℹ️ Planner Field Guide", expanded=False):
    st.markdown(
        """
- **Component ID & Specification:** Hardware part SKU and engineering configuration string.
- **Spec Tags:** Searchable technical tokens stored in `component_description`.
- **Commodity & Lead Time:** Procurement material group and supplier delivery window in days.
- **Strategy:** **BTO** (*Build-to-Order*), **CTO** (*Configure-to-Order*), **BTS** (*Build-to-Stock*), **BTP** (*Build-to-Plan*).
- **Demand Week / Version Week:** Target assembly week and forecast snapshot week recorded in the dataset.
- **Web Sandbox Mode:** All additions, quantity overrides, and cancellations modify browser session state only.
        """
    )

desk_df = df if active_desk == "All Scheduler Desks" else df[df["Scheduler Desk"] == active_desk].copy()

k1, k2, k3, k4 = st.columns(4)
k1.metric("Active Forecast Lines", f"{len(desk_df):,}")
k2.metric("Total Component Units", f"{int(desk_df['Forecast Qty'].sum()):,}" if not desk_df.empty else "0")
k3.metric("Avg Supplier Lead Time", f"{desk_df['Lead Time (Days)'].mean():.1f} days" if not desk_df.empty else "0 days")
k4.metric("Product Names Covered", desk_df["Product Name"].nunique() if not desk_df.empty else 0)


if not desk_df.empty:
    chart_left, chart_right = st.columns(2)
    with chart_left:
        st.subheader("Units by Commodity")
        comm_breakdown = desk_df.groupby("Commodity")["Forecast Qty"].sum().sort_values(ascending=False)
        st.bar_chart(comm_breakdown, height=220)
    with chart_right:
        st.subheader("Units by Fulfillment Strategy")
        strat_breakdown = desk_df.groupby("Strategy")["Forecast Qty"].sum().sort_values(ascending=False)
        st.bar_chart(strat_breakdown, height=220)

st.divider()

f1, f2, f3, f4 = st.columns([3, 2, 2, 2])
with f1:
    search = st.text_input("Quick Search", placeholder="SKU, Product Name, Channel...")
with f2:
    comm_opts = ["All Commodities"] + (sorted(desk_df["Commodity"].unique().tolist()) if not desk_df.empty else [])
    sel_comm = st.selectbox("Commodity Group", comm_opts)
with f3:
    strat_opts = ["All Strategies"] + (sorted(desk_df["Strategy"].unique().tolist()) if not desk_df.empty else [])
    sel_strat = st.selectbox("Fulfillment Strategy", strat_opts)
with f4:
    all_tags = sorted({
        tag.strip()
        for tags_str in desk_df["Spec Tags"].dropna()
        for tag in tags_str.split(",")
        if tag.strip()
    }) if not desk_df.empty else []
    sel_tags = st.multiselect("Spec Tags", all_tags, placeholder="Any tag")

filtered_df = desk_df.copy()
if sel_comm != "All Commodities":
    filtered_df = filtered_df[filtered_df["Commodity"] == sel_comm]
if sel_strat != "All Strategies":
    filtered_df = filtered_df[filtered_df["Strategy"] == sel_strat]
if sel_tags:
    filtered_df = filtered_df[
        filtered_df["Spec Tags"].apply(
            lambda s: all(t in [x.strip() for x in str(s).split(",")] for t in sel_tags)
        )
    ]
if search:
    mask = filtered_df.apply(lambda r: search.lower() in " ".join(r.astype(str)).lower(), axis=1)
    filtered_df = filtered_df[mask]

with st.expander("➕ Schedule New Component Demand", expanded=False):
    existing_channels = sorted(df["Channel"].dropna().unique().tolist()) if not df.empty else []
    existing_ccns = sorted(df["CCN"].dropna().unique().tolist()) if not df.empty else []
    existing_desks = sorted(df["Scheduler Desk"].dropna().unique().tolist()) if not df.empty else []
    existing_tags = sorted({
        tag.strip()
        for tags_str in df["Spec Tags"].dropna()
        for tag in tags_str.split(",")
        if tag.strip()
    }) if not df.empty else []

    helper_c1, helper_c2 = st.columns(2)
    with helper_c1:
        comp_preset = st.selectbox(
            "Pre-fill from Existing Component (Optional)",
            ["-- New Component --"] + [f"{r.comp_item_id} ({r.commodity})" for r in existing_comps.itertuples()],
        )
    with helper_c2:
        prod_preset = st.selectbox(
            "Pre-fill from Existing Product (Optional)",
            ["-- New Product --"] + [f"{r.product_id} - {r.product_name}" for r in existing_prods.itertuples()],
        )

    def_comp_id, def_comm, def_lt, def_cfg = "", None, 8, ""
    if comp_preset != "-- New Component --":
        chosen_cid = comp_preset.split(" (")[0]
        match_c = existing_comps[existing_comps["comp_item_id"].astype(str) == chosen_cid].iloc[0]
        def_comp_id, def_comm, def_lt, def_cfg = str(match_c["comp_item_id"]), match_c["commodity"], int(match_c["lead_time"]), match_c["cfg"]

    def_prod_id, def_prod_name = "", ""
    if prod_preset != "-- New Product --":
        chosen_pid = prod_preset.split(" - ")[0]
        match_p = existing_prods[existing_prods["product_id"].astype(str) == chosen_pid].iloc[0]
        def_prod_id, def_prod_name = str(match_p["product_id"]), match_p["product_name"]

    with st.form("planner_insert_form", clear_on_submit=True):
        c1, c2, c3 = st.columns(3)
        with c1:
            comp_id = st.text_input("Component SKU *", value=def_comp_id, max_chars=5, placeholder="e.g., 07G14").strip().upper()

            comm_list = existing_comms["commodity"].tolist() if not existing_comms.empty else []
            comm_idx = comm_list.index(def_comm) if def_comm in comm_list else None
            comm_val = st.selectbox(
                "Commodity Group *",
                options=comm_list,
                index=comm_idx,
                accept_new_options=True,
                placeholder="Select or type commodity...",
            )
            commodity = comm_val.strip() if comm_val else ""

            lead_time = st.number_input("Lead Time (Days) *", min_value=0, value=def_lt, step=1)
            cfg = st.text_input("Hardware Specification *", value=def_cfg, max_chars=100, placeholder="e.g., SSD_NB_M2_2280_256GB_PCIe_NVMe").strip()
            selected_tags = st.multiselect(
                "Spec Tags (Optional)",
                options=existing_tags,
                accept_new_options=True,
                placeholder="Pick or type tags...",
            )

        with c2:
            prod_id = st.text_input("Product ID *", value=def_prod_id, max_chars=10, placeholder="e.g., 61590").strip().upper()
            prod_name = st.text_input("Product Name *", value=def_prod_name, max_chars=100, placeholder="e.g., DINO2BTX").strip()

            chan_val = st.selectbox(
                "Sales Channel *",
                options=existing_channels,
                index=None,
                accept_new_options=True,
                placeholder="Select or type channel ID...",
            )
            channel_id = chan_val.strip().upper() if chan_val else ""

            ccn_val = st.selectbox(
                "Cost Center (CCN) *",
                options=existing_ccns,
                index=None,
                accept_new_options=True,
                placeholder="Select or type CCN...",
            )
            ccn = ccn_val.strip().upper() if ccn_val else ""

        with c3:
            desk_idx = existing_desks.index(active_desk) if active_desk in existing_desks else None
            desk_val = st.selectbox(
                "Scheduler Desk *",
                options=existing_desks,
                index=desk_idx,
                accept_new_options=True,
                placeholder="Select or type scheduler desk...",
            )
            scheduler = desk_val.strip() if desk_val else ""

            sc_type = st.selectbox("Fulfillment Strategy *", ["BTO", "CTO", "BTS", "BTP"])
            dmnd_date = st.date_input("Demand Week Start *")
            vrsn_date = st.date_input("Version Week Start *")
            qty = st.number_input("Forecast Quantity (Units) *", min_value=0, value=50, step=10)

        if st.form_submit_button("Publish Demand Line", type="primary"):
            required = [comp_id, commodity, cfg, prod_id, prod_name, channel_id, ccn, scheduler]
            if any(val == "" for val in required):
                st.error("Please fill in all required fields marked with *.")
            elif len(commodity) > 20 or len(channel_id) > 20 or len(ccn) > 10 or len(scheduler) > 100:
                st.error(
                    "One or more fields exceed schema limits "
                    "(Commodity <= 20, Channel <= 20, CCN <= 10, Scheduler <= 100 characters)."
                )
            elif dmnd_date < vrsn_date:
                st.error("Demand Week Start cannot be earlier than Version Week Start.")
            else:
                valid = True
  
                if not existing_prods.empty:
                    p_match = existing_prods[existing_prods["product_id"].astype(str).str.upper() == prod_id]
                    if not p_match.empty and p_match.iloc[0]["product_name"].strip().lower() != prod_name.lower():
                        st.error(
                            f"Product ID `{prod_id}` already exists as **{p_match.iloc[0]['product_name']}**. "
                            "Match that Product Name or enter a new Product ID."
                        )
                        valid = False
                
                if valid and not existing_comps.empty:
                    c_match = existing_comps[existing_comps["comp_item_id"].astype(str).str.upper() == comp_id]
                    if not c_match.empty and (
                        c_match.iloc[0]["commodity"].strip().lower() != commodity.lower()
                        or c_match.iloc[0]["cfg"].strip().lower() != cfg.lower()
                    ):
                        st.error(
                            f"Component SKU `{comp_id}` already exists under commodity **{c_match.iloc[0]['commodity']}** "
                            f"with specification `{c_match.iloc[0]['cfg']}`. Match those values or use a new SKU."
                        )
                        valid = False
                
                if valid and not existing_comms.empty:
                    cm_match = existing_comms[existing_comms["commodity"].str.lower() == commodity.lower()]
                    if not cm_match.empty and int(cm_match.iloc[0]["lead_time"]) != int(lead_time):
                        st.error(
                            f"Commodity **{commodity}** already has a lead time of **{cm_match.iloc[0]['lead_time']} days** "
                            f"(you entered {int(lead_time)} days)."
                        )
                        valid = False
                
                if valid and not df.empty:
                    cc_match = df[(df["Component ID"].astype(str).str.upper() == comp_id) & (df["Channel"].astype(str).str.upper() == channel_id)]
                    if not cc_match.empty and cc_match.iloc[0]["CCN"].strip().upper() != ccn:
                        st.error(
                            f"Component `{comp_id}` on Channel `{channel_id}` is already assigned to "
                            f"CCN **{cc_match.iloc[0]['CCN']}**."
                        )
                        valid = False
                
                if valid and not df.empty:
                    cp_match = df[(df["Component ID"].astype(str).str.upper() == comp_id) & (df["Product ID"].astype(str).str.upper() == prod_id)]
                    if not cp_match.empty and (
                        cp_match.iloc[0]["Scheduler Desk"].strip().lower() != scheduler.lower()
                        or cp_match.iloc[0]["Strategy"].strip().upper() != sc_type.upper()
                    ):
                        st.error(
                            f"Pair `{comp_id}` + `{prod_id}` is already assigned to "
                            f"**{cp_match.iloc[0]['Scheduler Desk']}** ({cp_match.iloc[0]['Strategy']})."
                        )
                        valid = False
                
                if valid and not df.empty:
                    dup_match = df[
                        (df["Component ID"].astype(str).str.upper() == comp_id)
                        & (df["Channel"].astype(str).str.upper() == channel_id)
                        & (df["Product ID"].astype(str).str.upper() == prod_id)
                    ]
                    if not dup_match.empty:
                        st.error(
                            f"A forecast line already exists for {comp_id} + {prod_name} + Channel {channel_id}. "
                            "Select that row below to override its quantity."
                        )
                        valid = False

                if valid:
                    clean_tags = sorted({t.strip()[:20] for t in selected_tags if t.strip()})
                    if not df.empty and not df[df["Component ID"].astype(str).str.upper() == comp_id].empty:
                        prior_tags = df[df["Component ID"].astype(str).str.upper() == comp_id].iloc[0]["Spec Tags"]
                        existing_tag_set = {t.strip() for t in str(prior_tags).split(",") if t.strip()}
                        merged_tags = ", ".join(sorted(existing_tag_set.union(clean_tags)))
                    else:
                        merged_tags = ", ".join(clean_tags)

                    new_row = pd.DataFrame(
                        [
                            {
                                "Scheduler Desk": scheduler,
                                "Component ID": comp_id,
                                "Commodity": commodity,
                                "Specification": cfg,
                                "Spec Tags": merged_tags,
                                "Product Name": prod_name,
                                "Product ID": prod_id,
                                "Strategy": sc_type,
                                "Channel": channel_id,
                                "CCN": ccn,
                                "Lead Time (Days)": int(lead_time),
                                "Demand Week": dmnd_date,
                                "Version Week": vrsn_date,
                                "Forecast Qty": int(qty),
                            }
                        ]
                    )

                    st.session_state["forecast_df"] = pd.concat([df, new_row], ignore_index=True)

                    if existing_prods.empty or existing_prods[existing_prods["product_id"].astype(str).str.upper() == prod_id].empty:
                        st.session_state["prods_df"] = pd.concat(
                            [existing_prods, pd.DataFrame([{"product_id": prod_id, "product_name": prod_name}])],
                            ignore_index=True,
                        )
                    if existing_comps.empty or existing_comps[existing_comps["comp_item_id"].astype(str).str.upper() == comp_id].empty:
                        st.session_state["comps_df"] = pd.concat(
                            [
                                existing_comps,
                                pd.DataFrame(
                                    [{"comp_item_id": comp_id, "commodity": commodity, "lead_time": int(lead_time), "cfg": cfg}]
                                ),
                            ],
                            ignore_index=True,
                        )
                    if existing_comms.empty or existing_comms[existing_comms["commodity"].str.lower() == commodity.lower()].empty:
                        st.session_state["comms_df"] = pd.concat(
                            [existing_comms, pd.DataFrame([{"commodity": commodity, "lead_time": int(lead_time)}])],
                            ignore_index=True,
                        )

                    st.session_state["session_edits"] += 1
                    st.success(f"Scheduled {qty} units of {comp_id} for {prod_name} (in browser session only).")
                    st.rerun()


st.subheader(f"Component Demand Schedule ({len(filtered_df)} lines)")
st.caption("Select any line on the left to override its forecast quantity, update its demand week, or cancel the line.")

selection = st.dataframe(
    filtered_df,
    use_container_width=True,
    hide_index=True,
    on_select="rerun",
    selection_mode="single-row",
)

selected_rows = selection.selection.rows
if selected_rows:
    row = filtered_df.iloc[selected_rows[0]]
    orig_idx = filtered_df.index[selected_rows[0]]
    st.info(
        f"**Selected Entry (Primary Key Locked):** SKU `{row['Component ID']}` → "
        f"Product `{row['Product ID']}` | Channel `{row['Channel']}`"
    )

    with st.form("demand_override_form"):
        e1, e2, e3 = st.columns(3)

        with e1:
            new_qty = st.number_input("Forecast Qty *", min_value=0, value=int(row["Forecast Qty"]), step=10)
            current_dmnd = pd.to_datetime(row["Demand Week"]).date()
            current_vrsn = pd.to_datetime(row["Version Week"]).date()
            new_dmnd = st.date_input("Demand Week *", value=current_dmnd)
            new_vrsn = st.date_input("Version Week *", value=current_vrsn)

        with e2:
            new_prod_name = st.text_input("Product Name *", value=str(row["Product Name"]), max_chars=100).strip()

            comm_opts_edit = sorted(existing_comms["commodity"].dropna().unique().tolist()) if not existing_comms.empty else []
            comm_idx_edit = comm_opts_edit.index(row["Commodity"]) if row["Commodity"] in comm_opts_edit else None
            comm_edit_val = st.selectbox(
                "Commodity Group *",
                options=comm_opts_edit,
                index=comm_idx_edit,
                accept_new_options=True,
                placeholder="Select or type commodity...",
            )
            new_comm = comm_edit_val.strip() if comm_edit_val else ""

            new_spec = st.text_input("Specification *", value=str(row["Specification"]), max_chars=100).strip()
            new_lt = st.number_input("Lead Time (Days) *", min_value=0, value=int(row["Lead Time (Days)"]), step=1)

        with e3:
            desk_opts_edit = sorted(df["Scheduler Desk"].dropna().unique().tolist())
            desk_idx_edit = desk_opts_edit.index(row["Scheduler Desk"]) if row["Scheduler Desk"] in desk_opts_edit else None
            desk_edit_val = st.selectbox(
                "Scheduler Desk *",
                options=desk_opts_edit,
                index=desk_idx_edit,
                accept_new_options=True,
            )
            new_desk = desk_edit_val.strip() if desk_edit_val else ""

            strat_list = ["BTO", "CTO", "BTS", "BTP"]
            strat_idx = strat_list.index(row["Strategy"]) if row["Strategy"] in strat_list else 0
            new_strat = st.selectbox("Fulfillment Strategy *", strat_list, index=strat_idx)

            ccn_opts_edit = sorted(df["CCN"].dropna().unique().tolist())
            ccn_idx_edit = ccn_opts_edit.index(row["CCN"]) if row["CCN"] in ccn_opts_edit else None
            ccn_edit_val = st.selectbox(
                "Cost Center (CCN) *",
                options=ccn_opts_edit,
                index=ccn_idx_edit,
                accept_new_options=True,
            )
            new_ccn = ccn_edit_val.strip().upper() if ccn_edit_val else ""

        existing_row_tags = [t.strip() for t in str(row["Spec Tags"]).split(",") if t.strip()]
        all_known_tags = sorted(
            {
                tag.strip()
                for tags_str in df["Spec Tags"].dropna()
                for tag in tags_str.split(",")
                if tag.strip()
            }.union(existing_row_tags)
        )
        new_tags_list = st.multiselect(
            "Spec Tags (Component-wide)",
            options=all_known_tags,
            default=existing_row_tags,
            accept_new_options=True,
        )

        btn_c1, btn_c2 = st.columns([3, 1])
        save_clicked = btn_c1.form_submit_button("Apply Changes", type="primary", use_container_width=True)
        delete_clicked = btn_c2.form_submit_button("Cancel Demand Line", use_container_width=True)

        if save_clicked:
            if any(v == "" for v in [new_prod_name, new_comm, new_spec, new_desk, new_ccn]):
                st.error("Please fill in all required fields marked with *.")
            elif len(new_comm) > 20 or len(new_ccn) > 10 or len(new_desk) > 100:
                st.error(
                    "One or more fields exceed schema limits "
                    "(Commodity <= 20, CCN <= 10, Scheduler Desk <= 100 characters)."
                )
            elif new_dmnd < new_vrsn:
                st.error(f"Demand Week ({new_dmnd}) cannot be earlier than Version Week ({new_vrsn}).")
            elif orig_idx not in st.session_state["forecast_df"].index:
                st.warning("Selected row no longer exists in session—refreshing view.")
            else:
                fdf = st.session_state["forecast_df"]
                comp_key = row["Component ID"]
                prod_key = row["Product ID"]
                chan_key = row["Channel"]

                
                fdf.at[orig_idx, "Forecast Qty"] = int(new_qty)
                fdf.at[orig_idx, "Demand Week"] = new_dmnd
                fdf.at[orig_idx, "Version Week"] = new_vrsn

                
                fdf.loc[fdf["Product ID"] == prod_key, "Product Name"] = new_prod_name
                fdf.loc[fdf["Component ID"] == comp_key, ["Commodity", "Specification"]] = [new_comm, new_spec]

                comms_df = st.session_state["comms_df"]
                existing_comm_row = comms_df[comms_df["commodity"] == new_comm]

                if new_comm != row["Commodity"] and not existing_comm_row.empty:
                    effective_lt = int(existing_comm_row.iloc[0]["lead_time"])
                else:
                    effective_lt = int(new_lt)
                    if existing_comm_row.empty:
                        st.session_state["comms_df"] = pd.concat(
                            [comms_df, pd.DataFrame([{"commodity": new_comm, "lead_time": effective_lt}])],
                            ignore_index=True,
                        )
                    else:
                        st.session_state["comms_df"].loc[
                            comms_df["commodity"] == new_comm, "lead_time"
                        ] = effective_lt

                fdf.loc[fdf["Commodity"] == new_comm, "Lead Time (Days)"] = effective_lt

                clean_tags_str = ", ".join(sorted({t.strip()[:20] for t in new_tags_list if t.strip()}))
                fdf.loc[fdf["Component ID"] == comp_key, "Spec Tags"] = clean_tags_str

                fdf.loc[
                    (fdf["Component ID"] == comp_key) & (fdf["Channel"] == chan_key),
                    "CCN",
                ] = new_ccn

                fdf.loc[
                    (fdf["Component ID"] == comp_key) & (fdf["Product ID"] == prod_key),
                    ["Scheduler Desk", "Strategy"],
                ] = [new_desk, new_strat]

                
                st.session_state["prods_df"].loc[
                    st.session_state["prods_df"]["product_id"] == prod_key, "product_name"
                ] = new_prod_name
                st.session_state["comps_df"].loc[
                    st.session_state["comps_df"]["comp_item_id"] == comp_key,
                    ["commodity", "cfg", "lead_time"],
                ] = [new_comm, new_spec, effective_lt]

                st.session_state["session_edits"] += 1
                st.success("Entry updated (with 3NF shared fields synced across matching keys)!")
                st.rerun()

        if delete_clicked:
            if orig_idx not in st.session_state["forecast_df"].index:
                st.warning("Selected row was already removed.")
            else:
                st.session_state["forecast_df"] = (
                    st.session_state["forecast_df"].drop(index=orig_idx).reset_index(drop=True)
                )
                st.session_state["session_edits"] += 1
                st.success("Demand line cancelled in browser session.")
                st.rerun()