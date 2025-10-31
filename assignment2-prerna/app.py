# app.py
import streamlit as st
import pandas as pd
import io
import logging
import sys
from datetime import datetime

# -------------------------
# Logger setup
# -------------------------
logger = logging.getLogger("allocation_app")
logger.setLevel(logging.INFO)
handler = logging.FileHandler("allocation_app.log")
formatter = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
handler.setFormatter(formatter)
logger.addHandler(handler)

# also log to console (helpful when running in Docker logs)
console_handler = logging.StreamHandler(sys.stdout)
console_handler.setFormatter(formatter)
logger.addHandler(console_handler)


def allocate_students(df: pd.DataFrame):
    """
    df: input dataframe with columns: Roll, Name, Email, CGPA, <faculty1>, <faculty2>, ...
    Each faculty column contains an integer rank (1..n) for that student.
    Returns:
      allocation_df: DataFrame with columns Roll, Name, Email, CGPA, Allocated (faculty code)
      fac_stats_df: DataFrame with counts per faculty for Pref 1..Pref n and Allocated count
    """
    try:
        # find index of CGPA column
        cols = df.columns.tolist()
        if "CGPA" not in cols:
            raise ValueError("Input CSV must contain a 'CGPA' column.")
        cgpa_idx = cols.index("CGPA")
        fac_cols = cols[cgpa_idx + 1 :]
        if len(fac_cols) == 0:
            raise ValueError("No faculty columns found after 'CGPA' in header.")
        n = len(fac_cols)
        logger.info(f"Detected {n} faculty columns: {fac_cols}")

        # ensure CGPA is numeric (coerce errors)
        df["CGPA"] = pd.to_numeric(df["CGPA"], errors="coerce")
        # If some CGPA are NaN, we'll treat them as lowest; log them.
        if df["CGPA"].isnull().any():
            logger.warning("Some CGPA values could not be parsed and are set to NaN. These rows will be placed last.")
        # sort by CGPA descending; stable sort keeps original order where equal
        df_sorted = df.sort_values(by="CGPA", ascending=False, na_position="last").reset_index(drop=True)

        allocated_list = []
        pref_ranks_used = []  # record pref rank used for debugging/stat
        # For each student, determine which faculty has rank == ((i % n) + 1)
        for i, row in df_sorted.iterrows():
            pref_rank = (i % n) + 1
            # find faculty where row[faculty] == pref_rank
            allocated_fac = None
            for fac in fac_cols:
                try:
                    val = int(row[fac])
                except Exception:
                    # If conversion fails, skip; but log
                    logger.debug(f"Row {i} Roll {row.get('Roll')} faculty {fac} value '{row.get(fac)}' not convertible to int.")
                    continue
                if val == pref_rank:
                    allocated_fac = fac
                    break
            if allocated_fac is None:
                # Unexpected; fallback: allocate to faculty with student's top preference (value==1)
                logger.warning(f"No faculty found for pref_rank={pref_rank} for student index {i}, Roll {row.get('Roll')}. Falling back to pref 1.")
                for fac in fac_cols:
                    try:
                        if int(row[fac]) == 1:
                            allocated_fac = fac
                            break
                    except Exception:
                        continue
                # if still None, pick faculty with smallest integer column header index (last resort)
                if allocated_fac is None:
                    allocated_fac = fac_cols[0]
                    logger.error(f"Fallback allocation to {allocated_fac} for student index {i}, Roll {row.get('Roll')}")
            allocated_list.append(allocated_fac)
            pref_ranks_used.append(pref_rank)

        allocation_df = df_sorted.loc[:, ["Roll", "Name", "Email", "CGPA"]].copy()
        allocation_df["Allocated"] = allocated_list
        allocation_df["Allocated_Pref_Rank"] = pref_ranks_used

        # Build faculty stats: counts of students who had this faculty as Pref 1..n
        # and counts allocated.
        fac_stats = []
        for fac in fac_cols:
            row = {"Fac": fac}
            # counts for each preference rank
            for r in range(1, n + 1):
                colname = f"Count Pref {r}"
                # count number of rows where df[fac] == r
                try:
                    cnt = int((df[fac].astype(str).str.strip() == str(r)).sum())
                except Exception:
                    # If conversion issues, do numeric compare
                    try:
                        cnt = int((pd.to_numeric(df[fac], errors='coerce') == r).sum())
                    except Exception:
                        cnt = 0
                row[colname] = cnt
            # allocated count
            row["Allocated Count"] = int((allocation_df["Allocated"] == fac).sum())
            fac_stats.append(row)
        fac_stats_df = pd.DataFrame(fac_stats)

        return allocation_df, fac_stats_df

    except Exception as e:
        logger.exception("Error during allocation")
        raise


# -------------------------
# Streamlit UI
# -------------------------
st.set_page_config(page_title="BTP/MTP Allocation", layout="wide")
st.title("BTP/MTP Allocation Tool (Round-robin by CGPA & preference rank)")

st.markdown(
    """
**Instructions**
1. Upload CSV file which has: `Roll, Name, Email, CGPA, <faculty1>, <faculty2>, ...`.
2. Each faculty column should contain the preference rank (1..n) for that student.
3. Click **Run Allocation** to generate:
   - Allocation CSV (Roll, Name, Email, CGPA, Allocated)
   - Faculty preference statistics CSV
"""
)

uploaded_file = st.file_uploader("Upload input CSV", type=["csv"])

if uploaded_file is not None:
    try:
        df_input = pd.read_csv(uploaded_file)
        st.write("Preview of uploaded data (first 10 rows):")
        st.dataframe(df_input.head(10))
        if st.button("Run Allocation"):
            with st.spinner("Running allocation..."):
                allocation_df, fac_stats_df = allocate_students(df_input)
            st.success("Allocation complete.")

            st.subheader("Allocation (first 20 rows)")
            st.dataframe(allocation_df.head(20))

            st.subheader("Faculty Preference Stats")
            st.dataframe(fac_stats_df)

            # provide CSV downloads
            buf_alloc = io.StringIO()
            allocation_df.to_csv(buf_alloc, index=False)
            buf_alloc.seek(0)
            st.download_button(
                label="Download allocation CSV",
                data=buf_alloc.getvalue(),
                file_name="output_btp_mtp_allocation.csv",
                mime="text/csv",
            )

            buf_fac = io.StringIO()
            fac_stats_df.to_csv(buf_fac, index=False)
            buf_fac.seek(0)
            st.download_button(
                label="Download faculty preference stats CSV",
                data=buf_fac.getvalue(),
                file_name="fac_preference_count.csv",
                mime="text/csv",
            )

    except Exception as e:
        st.error(f"Failed to read/process uploaded CSV: {e}")
        logger.exception("Failed to read/process uploaded CSV")
else:
    st.info("Please upload an input CSV file to start.")

# show last logs tail
try:
    with open("allocation_app.log", "r") as lf:
        lines = lf.readlines()[-20:]
        st.text("".join(lines))
except Exception:
    pass
