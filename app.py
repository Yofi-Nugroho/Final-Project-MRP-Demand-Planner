import os
import sqlite3
import pandas as pd
import streamlit as st

st.set_page_config(page_title="MRP Demand Planner Workbench (3NF)", layout="wide")

# --- Database Connection (Read-Only SQLite Snapshot) ---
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
        for col in df.columns:
            if "date" in col and not df.empty:
                df[col] = pd.to_datetime(df[col]).dt.date
        return df
    except (sqlite3.Error, pd.errors.DatabaseError) as e:
        st.error(f"Database query error: {e}")
        return pd.DataFrame()
    finally:
        conn.close()


def init_session_state(force_reload: bool = False):
    if force_reload or "tables" not in st.session_state:
        st.session_state["tables"] = {
            "forecast": fetch_df(
                """
                SELECT comp_item_id, channel_id, product_id,
                       dmnd_week_strt_date, mrp_fcst_qty, vrsn_week_strt_date
                FROM forecast
                ORDER BY comp_item_id, product_id, channel_id
                """
            ),
            "component": fetch_df(
                "SELECT comp_item_id, commodity, cfg FROM component ORDER BY comp_item_id"
            ),
            "commodity": fetch_df(
                "SELECT commodity, lead_time FROM commodity ORDER BY commodity"
            ),
            "product": fetch_df(
                "SELECT product_id, product_name FROM product ORDER BY product_id"
            ),
            "version": fetch_df(
                "SELECT vrsn_week_strt_date FROM version ORDER BY vrsn_week_strt_date"
            ),
            "component_channel": fetch_df(
                "SELECT comp_item_id, channel_id, ccn FROM component_channel ORDER BY comp_item_id, channel_id"
            ),
            "component_product": fetch_df(
                """
                SELECT comp_item_id, product_id, scheduler_name, supply_chain_type
                FROM component_product
                ORDER BY comp_item_id, product_id
                """
            ),
            "component_description": fetch_df(
                "SELECT comp_item_id, itm_desc FROM component_description ORDER BY comp_item_id, itm_desc"
            ),
        }
        st.session_state["session_edits"] = 0


init_session_state()
T = st.session_state["tables"]

# --- Sidebar Navigation & Sandbox Controls ---
with st.sidebar:
    st.title("MRP 3NF Workbench")
    st.caption("Read-only SQLite snapshot + in-browser session sandbox.")
    page = st.radio(
        "Workspace View",
        [
            "📊 Forecast Schedule (Master-Detail)",
            "🗂️ 3NF Master & Junction Tables",
        ],
    )
    st.divider()
    st.metric("Sandbox Edits Active", st.session_state["session_edits"])
    if st.session_state["session_edits"] > 0:
        if st.button("Reset Sandbox to DB Baseline", use_container_width=True):
            init_session_state(force_reload=True)
            st.rerun()

    st.divider()
    with st.expander("📐 8-Table 3NF Schema Map", expanded=False):
        st.markdown(
            """
- **`forecast`** *(Fact)*: `(comp_item_id, channel_id, product_id)` PK
- **`component`**: `comp_item_id` PK → `commodity` FK, `cfg`
- **`commodity`**: `commodity` PK → `lead_time`
- **`product`**: `product_id` PK → `product_name`
- **`version`**: `vrsn_week_strt_date` PK
- **`component_channel`**: `(comp_item_id, channel_id)` PK → `ccn`
- **`component_product`**: `(comp_item_id, product_id)` PK → `scheduler_name`, `supply_chain_type`
- **`component_description`**: `(comp_item_id, itm_desc)` PK *(1NF atomic tags)*
            """
        )

# ==============================================================================
# VIEW 1: FORECAST FACT TABLE (MASTER) + 3NF ENTITY BREAKDOWN (DETAIL)
# ==============================================================================
if page == "📊 Forecast Schedule (Master-Detail)":
    st.title("Forecast Fact Table & 3NF Entity Inspector")
    st.caption(
        "Displays only the normalized `forecast` table (`6` columns). "
        "Select any row to resolve its Foreign Keys across parent & junction tables."
    )

    fcst_df = T["forecast"]

    # KPIs
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Forecast Fact Rows", f"{len(fcst_df):,}")
    k2.metric("Total Forecast Qty", f"{int(fcst_df['mrp_fcst_qty'].sum()):,}" if not fcst_df.empty else "0")
    k3.metric("Distinct Components (FK)", fcst_df["comp_item_id"].nunique() if not fcst_df.empty else 0)
    k4.metric("Distinct Products (FK)", fcst_df["product_id"].nunique() if not fcst_df.empty else 0)

    # Filters on Forecast Fact Columns
    f1, f2, f3 = st.columns([3, 2, 2])
    with f1:
        search_q = st.text_input("Search Forecast Keys", placeholder="Filter by Component ID, Product ID, Channel...")
    with f2:
        ch_opts = ["All Channels"] + (sorted(fcst_df["channel_id"].astype(str).unique().tolist()) if not fcst_df.empty else [])
        sel_ch = st.selectbox("Channel ID", ch_opts)
    with f3:
        vrsn_opts = ["All Versions"] + (sorted([str(d) for d in fcst_df["vrsn_week_strt_date"].unique()]) if not fcst_df.empty else [])
        sel_vrsn = st.selectbox("Version Week", vrsn_opts)

    view_fcst = fcst_df.copy()
    if sel_ch != "All Channels":
        view_fcst = view_fcst[view_fcst["channel_id"].astype(str) == sel_ch]
    if sel_vrsn != "All Versions":
        view_fcst = view_fcst[view_fcst["vrsn_week_strt_date"].astype(str) == sel_vrsn]
    if search_q:
        mask = view_fcst.apply(lambda r: search_q.lower() in " ".join(r.astype(str)).lower(), axis=1)
        view_fcst = view_fcst[mask]

    # Insert New Forecast Fact Line (Enforcing FK Existence)
    with st.expander("➕ Insert New `forecast` Row (FK-Validated)", expanded=False):
        st.caption(
            "In 3NF, `forecast` only stores foreign keys and line-item metrics. "
            "Parent entities must exist in `component`, `product`, `version`, `component_channel`, and `component_product` "
            "(create missing master records in **3NF Master & Junction Tables** first)."
        )
        with st.form("insert_forecast_fact_form", clear_on_submit=True):
            ic1, ic2, ic3 = st.columns(3)
            with ic1:
                comp_choices = sorted(T["component"]["comp_item_id"].astype(str).unique().tolist())
                new_f_comp = st.selectbox("`comp_item_id` (FK) *", comp_choices)
                prod_choices = sorted(T["product"]["product_id"].astype(str).unique().tolist())
                new_f_prod = st.selectbox("`product_id` (FK) *", prod_choices)
            with ic2:
                chan_choices = sorted(T["component_channel"]["channel_id"].astype(str).unique().tolist())
                new_f_chan = st.selectbox("`channel_id` (FK) *", chan_choices)
                vrsn_choices = sorted(T["version"]["vrsn_week_strt_date"].tolist())
                new_f_vrsn = st.selectbox("`vrsn_week_strt_date` (FK) *", vrsn_choices)
            with ic3:
                new_f_dmnd = st.date_input("`dmnd_week_strt_date` *")
                new_f_qty = st.number_input("`mrp_fcst_qty` *", min_value=0, value=100, step=10)

            if st.form_submit_button("Insert Forecast Row", type="primary"):
                if new_f_dmnd < new_f_vrsn:
                    st.error(f"Demand Week ({new_f_dmnd}) cannot be earlier than Version Week ({new_f_vrsn}).")
                else:
                    # Check junction FKs & composite PK
                    cc_exists = not T["component_channel"][
                        (T["component_channel"]["comp_item_id"].astype(str) == str(new_f_comp))
                        & (T["component_channel"]["channel_id"].astype(str) == str(new_f_chan))
                    ].empty
                    cp_exists = not T["component_product"][
                        (T["component_product"]["comp_item_id"].astype(str) == str(new_f_comp))
                        & (T["component_product"]["product_id"].astype(str) == str(new_f_prod))
                    ].empty
                    dup_pk = not fcst_df[
                        (fcst_df["comp_item_id"].astype(str) == str(new_f_comp))
                        & (fcst_df["channel_id"].astype(str) == str(new_f_chan))
                        & (fcst_df["product_id"].astype(str) == str(new_f_prod))
                    ].empty

                    if not cc_exists:
                        st.error(
                            f"Foreign Key Constraint Failed: Pair `({new_f_comp}, {new_f_chan})` does not exist "
                            "in `component_channel`. Add it in **3NF Master & Junction Tables** first."
                        )
                    elif not cp_exists:
                        st.error(
                            f"Foreign Key Constraint Failed: Pair `({new_f_comp}, {new_f_prod})` does not exist "
                            "in `component_product`. Add it in **3NF Master & Junction Tables** first."
                        )
                    elif dup_pk:
                        st.error(
                            f"Primary Key Violation: Forecast row `({new_f_comp}, {new_f_chan}, {new_f_prod})` already exists."
                        )
                    else:
                        # Preserve original ID dtypes
                        comp_val = T["component"][T["component"]["comp_item_id"].astype(str) == str(new_f_comp)].iloc[0]["comp_item_id"]
                        prod_val = T["product"][T["product"]["product_id"].astype(str) == str(new_f_prod)].iloc[0]["product_id"]
                        add_df = pd.DataFrame(
                            [
                                {
                                    "comp_item_id": comp_val,
                                    "channel_id": new_f_chan,
                                    "product_id": prod_val,
                                    "dmnd_week_strt_date": new_f_dmnd,
                                    "mrp_fcst_qty": int(new_f_qty),
                                    "vrsn_week_strt_date": new_f_vrsn,
                                }
                            ]
                        )
                        T["forecast"] = pd.concat([fcst_df, add_df], ignore_index=True)
                        st.session_state["session_edits"] += 1
                        st.success("Inserted new `forecast` fact row!")
                        st.rerun()

    # Master Table: Only `forecast`
    st.subheader(f"`forecast` Table ({len(view_fcst)} rows)")
    st.caption("Click the checkbox on the left of any row to inspect its normalized 3NF parent/junction entities or edit the forecast line.")

    sel = st.dataframe(
        view_fcst,
        use_container_width=True,
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
    )

    # Detail View: Resolved 3NF Entities + Fact Row Editor
    if sel.selection.rows:
        r = view_fcst.iloc[sel.selection.rows[0]]
        orig_idx = view_fcst.index[sel.selection.rows[0]]
        cid, pid, chid = r["comp_item_id"], r["product_id"], r["channel_id"]

        st.divider()
        st.subheader(f"🔍 3NF Foreign-Key Resolution for PK `({cid}, {chid}, {pid})`")

        # Lookup related normalized records
        comp_rec = T["component"][T["component"]["comp_item_id"].astype(str) == str(cid)]
        comm_name = comp_rec.iloc[0]["commodity"] if not comp_rec.empty else "N/A"
        cfg_val = comp_rec.iloc[0]["cfg"] if not comp_rec.empty else "N/A"

        comm_rec = T["commodity"][T["commodity"]["commodity"] == comm_name]
        lt_val = int(comm_rec.iloc[0]["lead_time"]) if not comm_rec.empty else "N/A"

        prod_rec = T["product"][T["product"]["product_id"].astype(str) == str(pid)]
        pname_val = prod_rec.iloc[0]["product_name"] if not prod_rec.empty else "N/A"

        cc_rec = T["component_channel"][
            (T["component_channel"]["comp_item_id"].astype(str) == str(cid))
            & (T["component_channel"]["channel_id"].astype(str) == str(chid))
        ]
        ccn_val = cc_rec.iloc[0]["ccn"] if not cc_rec.empty else "N/A"

        cp_rec = T["component_product"][
            (T["component_product"]["comp_item_id"].astype(str) == str(cid))
            & (T["component_product"]["product_id"].astype(str) == str(pid))
        ]
        desk_val = cp_rec.iloc[0]["scheduler_name"] if not cp_rec.empty else "N/A"
        strat_val = cp_rec.iloc[0]["supply_chain_type"] if not cp_rec.empty else "N/A"

        desc_recs = T["component_description"][T["component_description"]["comp_item_id"].astype(str) == str(cid)]
        tags_list = desc_recs["itm_desc"].tolist() if not desc_recs.empty else []

        # Display normalized entity cards
        d1, d2, d3 = st.columns(3)
        with d1:
            st.markdown("##### 📦 `component` & `commodity`")
            st.info(
                f"**Component ID:** `{cid}`\n\n"
                f"**Specification (`cfg`):** `{cfg_val}`\n\n"
                f"**Commodity (FK):** `{comm_name}`\n\n"
                f"**Supplier Lead Time:** `{lt_val} days` *(from `commodity`)*"
            )
        with d2:
            st.markdown("##### 💻 `product` & `component_product`")
            st.info(
                f"**Product ID:** `{pid}`\n\n"
                f"**Product Name:** `{pname_val}` *(from `product`)*\n\n"
                f"**Scheduler Desk:** `{desk_val}` *(from `component_product`)*\n\n"
                f"**Strategy:** `{strat_val}` *(from `component_product`)*"
            )
        with d3:
            st.markdown("##### 🚚 `component_channel` & `component_description`")
            tags_formatted = ", ".join(f"`{t}`" for t in tags_list) if tags_list else "_None_"
            st.info(
                f"**Channel ID:** `{chid}`\n\n"
                f"**Cost Center (`CCN`):** `{ccn_val}` *(from `component_channel`)*\n\n"
                f"**Atomic Spec Tags (`component_description`):**\n{tags_formatted}"
            )

        # Edit ONLY `forecast` fact columns here (master attributes belong in View 2)
        st.markdown("##### ✏️ Edit `forecast` Line Attributes (Fact-Level Only)")
        st.caption("To edit `Product Name`, `Lead Time`, `CCN`, or `Strategy`, switch to **3NF Master & Junction Tables** in the sidebar.")
        with st.form("edit_forecast_fact_form"):
            ec1, ec2, ec3 = st.columns(3)
            with ec1:
                upd_qty = st.number_input("`mrp_fcst_qty` *", min_value=0, value=int(r["mrp_fcst_qty"]), step=10)
            with ec2:
                upd_dmnd = st.date_input("`dmnd_week_strt_date` *", value=pd.to_datetime(r["dmnd_week_strt_date"]).date())
            with ec3:
                vrsn_list = sorted(T["version"]["vrsn_week_strt_date"].tolist())
                curr_v = pd.to_datetime(r["vrsn_week_strt_date"]).date()
                v_idx = vrsn_list.index(curr_v) if curr_v in vrsn_list else 0
                upd_vrsn = st.selectbox("`vrsn_week_strt_date` (FK) *", vrsn_list, index=v_idx)

            b1, b2 = st.columns([3, 1])
            save_f = b1.form_submit_button("Update Forecast Line", type="primary", use_container_width=True)
            del_f = b2.form_submit_button("Delete Forecast Line", use_container_width=True)

            if save_f:
                if upd_dmnd < upd_vrsn:
                    st.error(f"Demand Week ({upd_dmnd}) cannot be earlier than Version Week ({upd_vrsn}).")
                elif orig_idx not in T["forecast"].index:
                    st.warning("Row no longer exists.")
                else:
                    T["forecast"].at[orig_idx, "mrp_fcst_qty"] = int(upd_qty)
                    T["forecast"].at[orig_idx, "dmnd_week_strt_date"] = upd_dmnd
                    T["forecast"].at[orig_idx, "vrsn_week_strt_date"] = upd_vrsn
                    st.session_state["session_edits"] += 1
                    st.success("Updated `forecast` fact row!")
                    st.rerun()

            if del_f:
                if orig_idx in T["forecast"].index:
                    T["forecast"] = T["forecast"].drop(index=orig_idx).reset_index(drop=True)
                    st.session_state["session_edits"] += 1
                    st.success("Deleted `forecast` fact row.")
                    st.rerun()

# ==============================================================================
# VIEW 2: INDIVIDUAL 3NF MASTER & JUNCTION TABLES EDITOR
# ==============================================================================
else:
    st.title("3NF Master & Junction Tables")
    st.caption(
        "Inspect, insert, or edit individual normalized tables. Changes made here automatically "
        "reflect in the **Forecast Schedule** entity inspector—demonstrating anomaly-free 3NF updates."
    )

    ENTITY_META = {
        "commodity": {
            "pk": ["commodity"],
            "desc": "**Parent Table (`commodity`):** Stores procurement material groups and their supplier lead times (`commodity` → `lead_time`).",
        },
        "product": {
            "pk": ["product_id"],
            "desc": "**Parent Table (`product`):** Stores finished hardware models (`product_id` → `product_name`).",
        },
        "component": {
            "pk": ["comp_item_id"],
            "desc": "**Entity Table (`component`):** Links each SKU to its `commodity` FK and engineering configuration (`cfg`).",
        },
        "component_channel": {
            "pk": ["comp_item_id", "channel_id"],
            "desc": "**Junction Table (`component_channel`):** Maps `(comp_item_id, channel_id)` to Cost Center (`ccn`).",
        },
        "component_product": {
            "pk": ["comp_item_id", "product_id"],
            "desc": "**Junction Table (`component_product`):** Maps `(comp_item_id, product_id)` to `scheduler_name` and `supply_chain_type`.",
        },
        "component_description": {
            "pk": ["comp_item_id", "itm_desc"],
            "desc": "**1NF Atomic Attribute Table (`component_description`):** Stores multi-valued technical tags one per row.",
        },
        "version": {
            "pk": ["vrsn_week_strt_date"],
            "desc": "**Parent Table (`version`):** Valid MRP forecast snapshot week dates.",
        },
    }

    selected_table = st.selectbox("Select Normalized Table", list(ENTITY_META.keys()))
    meta = ENTITY_META[selected_table]
    pk_cols = meta["pk"]
    st.info(f"{meta['desc']}  \n**Primary Key:** `({', '.join(pk_cols)})` *(locked when editing existing rows)*")

    curr_df = T[selected_table]

    # --- Add New Record to Selected 3NF Table ---
    with st.expander(f"➕ Add New Record to `{selected_table}`", expanded=False):
        with st.form(f"add_{selected_table}_form", clear_on_submit=True):
            if selected_table == "commodity":
                a_comm = st.text_input("`commodity` (PK, max 20 chars) *", max_chars=20).strip()
                a_lt = st.number_input("`lead_time` (Days) *", min_value=0, value=10, step=1)
                if st.form_submit_button("Insert into `commodity`", type="primary"):
                    if not a_comm:
                        st.error("`commodity` is required.")
                    elif a_comm.lower() in curr_df["commodity"].str.lower().values:
                        st.error(f"Primary Key `{a_comm}` already exists in `commodity`.")
                    else:
                        T["commodity"] = pd.concat(
                            [curr_df, pd.DataFrame([{"commodity": a_comm, "lead_time": int(a_lt)}])],
                            ignore_index=True,
                        )
                        st.session_state["session_edits"] += 1
                        st.success(f"Added `{a_comm}` to `commodity`.")
                        st.rerun()

            elif selected_table == "product":
                a_pid = st.text_input("`product_id` (PK) *").strip().upper()
                a_pname = st.text_input("`product_name` (max 100 chars) *", max_chars=100).strip()
                if st.form_submit_button("Insert into `product`", type="primary"):
                    if not a_pid or not a_pname:
                        st.error("Both `product_id` and `product_name` are required.")
                    elif a_pid in curr_df["product_id"].astype(str).str.upper().values:
                        st.error(f"Primary Key `{a_pid}` already exists in `product`.")
                    else:
                        pid_typed = int(a_pid) if a_pid.isdigit() and pd.api.types.is_integer_dtype(curr_df["product_id"]) else a_pid
                        T["product"] = pd.concat(
                            [curr_df, pd.DataFrame([{"product_id": pid_typed, "product_name": a_pname}])],
                            ignore_index=True,
                        )
                        st.session_state["session_edits"] += 1
                        st.success(f"Added `{a_pid}` to `product`.")
                        st.rerun()

            elif selected_table == "component":
                a_cid = st.text_input("`comp_item_id` (PK, max 5 chars) *", max_chars=5).strip().upper()
                a_c_comm = st.selectbox("`commodity` (FK) *", sorted(T["commodity"]["commodity"].tolist()))
                a_cfg = st.text_input("`cfg` (Specification, max 100 chars) *", max_chars=100).strip()
                if st.form_submit_button("Insert into `component`", type="primary"):
                    if not a_cid or not a_cfg:
                        st.error("All fields are required.")
                    elif a_cid in curr_df["comp_item_id"].astype(str).str.upper().values:
                        st.error(f"Primary Key `{a_cid}` already exists in `component`.")
                    else:
                        T["component"] = pd.concat(
                            [curr_df, pd.DataFrame([{"comp_item_id": a_cid, "commodity": a_c_comm, "cfg": a_cfg}])],
                            ignore_index=True,
                        )
                        st.session_state["session_edits"] += 1
                        st.success(f"Added `{a_cid}` to `component`.")
                        st.rerun()

            elif selected_table == "component_channel":
                a_cc_cid = st.selectbox("`comp_item_id` (PK, FK) *", sorted(T["component"]["comp_item_id"].astype(str).tolist()))
                a_cc_ch = st.text_input("`channel_id` (PK, max 20 chars) *", max_chars=20).strip().upper()
                a_ccn = st.text_input("`ccn` (Cost Center, max 10 chars) *", max_chars=10).strip().upper()
                if st.form_submit_button("Insert into `component_channel`", type="primary"):
                    if not a_cc_ch or not a_ccn:
                        st.error("All fields are required.")
                    elif not curr_df[
                        (curr_df["comp_item_id"].astype(str) == str(a_cc_cid))
                        & (curr_df["channel_id"].astype(str).str.upper() == a_cc_ch)
                    ].empty:
                        st.error(f"Composite PK `({a_cc_cid}, {a_cc_ch})` already exists in `component_channel`.")
                    else:
                        cid_typed = T["component"][T["component"]["comp_item_id"].astype(str) == str(a_cc_cid)].iloc[0]["comp_item_id"]
                        T["component_channel"] = pd.concat(
                            [curr_df, pd.DataFrame([{"comp_item_id": cid_typed, "channel_id": a_cc_ch, "ccn": a_ccn}])],
                            ignore_index=True,
                        )
                        st.session_state["session_edits"] += 1
                        st.success(f"Added `({a_cc_cid}, {a_cc_ch})` to `component_channel`.")
                        st.rerun()

            elif selected_table == "component_product":
                a_cp_cid = st.selectbox("`comp_item_id` (PK, FK) *", sorted(T["component"]["comp_item_id"].astype(str).tolist()))
                a_cp_pid = st.selectbox("`product_id` (PK, FK) *", sorted(T["product"]["product_id"].astype(str).tolist()))
                a_desk = st.text_input("`scheduler_name` (max 100 chars) *", max_chars=100).strip()
                a_strat = st.selectbox("`supply_chain_type` *", ["BTO", "CTO", "BTS", "BTP"])
                if st.form_submit_button("Insert into `component_product`", type="primary"):
                    if not a_desk:
                        st.error("`scheduler_name` is required.")
                    elif not curr_df[
                        (curr_df["comp_item_id"].astype(str) == str(a_cp_cid))
                        & (curr_df["product_id"].astype(str) == str(a_cp_pid))
                    ].empty:
                        st.error(f"Composite PK `({a_cp_cid}, {a_cp_pid})` already exists in `component_product`.")
                    else:
                        cid_typed = T["component"][T["component"]["comp_item_id"].astype(str) == str(a_cp_cid)].iloc[0]["comp_item_id"]
                        pid_typed = T["product"][T["product"]["product_id"].astype(str) == str(a_cp_pid)].iloc[0]["product_id"]
                        T["component_product"] = pd.concat(
                            [
                                curr_df,
                                pd.DataFrame(
                                    [
                                        {
                                            "comp_item_id": cid_typed,
                                            "product_id": pid_typed,
                                            "scheduler_name": a_desk,
                                            "supply_chain_type": a_strat,
                                        }
                                    ]
                                ),
                            ],
                            ignore_index=True,
                        )
                        st.session_state["session_edits"] += 1
                        st.success(f"Added `({a_cp_cid}, {a_cp_pid})` to `component_product`.")
                        st.rerun()

            elif selected_table == "component_description":
                a_cd_cid = st.selectbox("`comp_item_id` (PK, FK) *", sorted(T["component"]["comp_item_id"].astype(str).tolist()))
                a_tag = st.text_input("`itm_desc` (Atomic Spec Tag, max 20 chars) *", max_chars=20).strip()
                if st.form_submit_button("Insert into `component_description`", type="primary"):
                    if not a_tag:
                        st.error("`itm_desc` is required.")
                    elif not curr_df[
                        (curr_df["comp_item_id"].astype(str) == str(a_cd_cid))
                        & (curr_df["itm_desc"].str.lower() == a_tag.lower())
                    ].empty:
                        st.error(f"Tag `{a_tag}` already exists for component `{a_cd_cid}`.")
                    else:
                        cid_typed = T["component"][T["component"]["comp_item_id"].astype(str) == str(a_cd_cid)].iloc[0]["comp_item_id"]
                        T["component_description"] = pd.concat(
                            [curr_df, pd.DataFrame([{"comp_item_id": cid_typed, "itm_desc": a_tag}])],
                            ignore_index=True,
                        )
                        st.session_state["session_edits"] += 1
                        st.success(f"Added tag `{a_tag}` to `{a_cd_cid}`.")
                        st.rerun()

            elif selected_table == "version":
                a_vdate = st.date_input("`vrsn_week_strt_date` (PK) *")
                if st.form_submit_button("Insert into `version`", type="primary"):
                    if a_vdate in curr_df["vrsn_week_strt_date"].values:
                        st.error(f"Version date `{a_vdate}` already exists.")
                    else:
                        T["version"] = pd.concat(
                            [curr_df, pd.DataFrame([{"vrsn_week_strt_date": a_vdate}])],
                            ignore_index=True,
                        )
                        st.session_state["session_edits"] += 1
                        st.success(f"Added `{a_vdate}` to `version`.")
                        st.rerun()

    # --- Display Selected 3NF Table ---
    st.subheader(f"`{selected_table}` ({len(curr_df)} rows)")
    t_search = st.text_input(f"Filter `{selected_table}`", placeholder="Search any column...")
    view_t = curr_df.copy()
    if t_search:
        mask = view_t.apply(lambda r: t_search.lower() in " ".join(r.astype(str)).lower(), axis=1)
        view_t = view_t[mask]

    t_sel = st.dataframe(
        view_t,
        use_container_width=True,
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
    )

    # --- Edit / Delete Selected Record in 3NF Table ---
    if t_sel.selection.rows:
        erow = view_t.iloc[t_sel.selection.rows[0]]
        eidx = view_t.index[t_sel.selection.rows[0]]
        pk_display = ", ".join(f"{k}={erow[k]}" for k in pk_cols)
        st.info(f"**Editing `{selected_table}` Record (PK Locked):** `{pk_display}`")

        if selected_table in ["version", "component_description"]:
            st.caption("All columns in this table are part of its Primary Key. Use Delete below if you need to remove it.")
            if st.button(f"Delete Record from `{selected_table}`", type="primary"):
                # Prevent deleting a version date referenced by forecast
                if selected_table == "version" and erow["vrsn_week_strt_date"] in T["forecast"]["vrsn_week_strt_date"].values:
                    st.error("Cannot delete: this `vrsn_week_strt_date` is still referenced by rows in `forecast` (FK constraint).")
                else:
                    T[selected_table] = curr_df.drop(index=eidx).reset_index(drop=True)
                    st.session_state["session_edits"] += 1
                    st.success("Record deleted.")
                    st.rerun()
        else:
            with st.form(f"edit_{selected_table}_form"):
                if selected_table == "commodity":
                    e_lt = st.number_input("`lead_time` (Days) *", min_value=0, value=int(erow["lead_time"]), step=1)
                elif selected_table == "product":
                    e_pname = st.text_input("`product_name` *", value=str(erow["product_name"]), max_chars=100).strip()
                elif selected_table == "component":
                    comm_list = sorted(T["commodity"]["commodity"].tolist())
                    c_idx = comm_list.index(erow["commodity"]) if erow["commodity"] in comm_list else 0
                    e_comm = st.selectbox("`commodity` (FK) *", comm_list, index=c_idx)
                    e_cfg = st.text_input("`cfg` (Specification) *", value=str(erow["cfg"]), max_chars=100).strip()
                elif selected_table == "component_channel":
                    e_ccn = st.text_input("`ccn` (Cost Center) *", value=str(erow["ccn"]), max_chars=10).strip().upper()
                elif selected_table == "component_product":
                    e_desk = st.text_input("`scheduler_name` *", value=str(erow["scheduler_name"]), max_chars=100).strip()
                    s_opts = ["BTO", "CTO", "BTS", "BTP"]
                    s_idx = s_opts.index(erow["supply_chain_type"]) if erow["supply_chain_type"] in s_opts else 0
                    e_strat = st.selectbox("`supply_chain_type` *", s_opts, index=s_idx)

                eb1, eb2 = st.columns([3, 1])
                save_t = eb1.form_submit_button("Save Entity Changes", type="primary", use_container_width=True)
                del_t = eb2.form_submit_button("Delete Record", use_container_width=True)

                if save_t:
                    if selected_table == "commodity":
                        T["commodity"].at[eidx, "lead_time"] = int(e_lt)
                    elif selected_table == "product":
                        if not e_pname:
                            st.error("`product_name` cannot be empty.")
                            st.stop()
                        T["product"].at[eidx, "product_name"] = e_pname
                    elif selected_table == "component":
                        if not e_cfg:
                            st.error("`cfg` cannot be empty.")
                            st.stop()
                        T["component"].at[eidx, "commodity"] = e_comm
                        T["component"].at[eidx, "cfg"] = e_cfg
                    elif selected_table == "component_channel":
                        if not e_ccn:
                            st.error("`ccn` cannot be empty.")
                            st.stop()
                        T["component_channel"].at[eidx, "ccn"] = e_ccn
                    elif selected_table == "component_product":
                        if not e_desk:
                            st.error("`scheduler_name` cannot be empty.")
                            st.stop()
                        T["component_product"].at[eidx, "scheduler_name"] = e_desk
                        T["component_product"].at[eidx, "supply_chain_type"] = e_strat

                    st.session_state["session_edits"] += 1
                    st.success(
                        f"Updated `{selected_table}`! Switch to **Forecast Schedule** to see this change "
                        "reflected automatically across all referencing rows."
                    )
                    st.rerun()

                if del_t:
                    # Referential Integrity Check before allowing delete
                    blocked = False
                    if selected_table == "commodity" and erow["commodity"] in T["component"]["commodity"].values:
                        st.error("FK Constraint: Cannot delete a `commodity` still used by rows in `component`.")
                        blocked = True
                    elif selected_table == "product" and (
                        erow["product_id"] in T["forecast"]["product_id"].values
                        or erow["product_id"] in T["component_product"]["product_id"].values
                    ):
                        st.error("FK Constraint: Cannot delete a `product` still referenced in `forecast` or `component_product`.")
                        blocked = True
                    elif selected_table == "component" and (
                        erow["comp_item_id"] in T["forecast"]["comp_item_id"].values
                        or erow["comp_item_id"] in T["component_channel"]["comp_item_id"].values
                        or erow["comp_item_id"] in T["component_product"]["comp_item_id"].values
                    ):
                        st.error("FK Constraint: Cannot delete a `component` still referenced by child tables.")
                        blocked = True
                    elif selected_table == "component_channel" and not T["forecast"][
                        (T["forecast"]["comp_item_id"] == erow["comp_item_id"])
                        & (T["forecast"]["channel_id"] == erow["channel_id"])
                    ].empty:
                        st.error("FK Constraint: Cannot delete a `component_channel` pair still referenced by `forecast`.")
                        blocked = True
                    elif selected_table == "component_product" and not T["forecast"][
                        (T["forecast"]["comp_item_id"] == erow["comp_item_id"])
                        & (T["forecast"]["product_id"] == erow["product_id"])
                    ].empty:
                        st.error("FK Constraint: Cannot delete a `component_product` pair still referenced by `forecast`.")
                        blocked = True

                    if not blocked:
                        T[selected_table] = curr_df.drop(index=eidx).reset_index(drop=True)
                        st.session_state["session_edits"] += 1
                        st.success(f"Deleted record from `{selected_table}`.")
                        st.rerun()