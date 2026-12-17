"""InPost UK province and town/city locker postcode explorer."""

import html
import folium
import pandas as pd
import requests
import streamlit as st
from streamlit_folium import st_folium

API = "https://api-uk.easypack24.net/v4"
TIMEOUT = 30

st.set_page_config(page_title="InPost UK Locker Postcode Explorer", page_icon="📦", layout="wide")
st.title("InPost UK — Locker Postcode Explorer")
st.caption("Explore InPost machine records by province and town/city, view locker postcodes on a map, and download the results.")


@st.cache_data(ttl=900, show_spinner=False)
def load_machines():
    """Fetch machine records and follow API-provided pagination links."""
    session = requests.Session()
    url = f"{API}/machines"
    params = {"limit": 10000}
    found = {}
    expected = 0
    pages = 0
    pagination_note = ""

    while url and pages < 100:
        response = session.get(url, params=params if pages == 0 else None, timeout=TIMEOUT)
        response.raise_for_status()
        payload = response.json()

        if pages == 0:
            expected = int(payload.get("total_count", 0) or 0)

        batch = payload.get("_embedded", {}).get("machines", [])
        for machine in batch:
            machine_id = str(machine.get("id") or "")
            if machine_id:
                found[machine_id] = machine

        pages += 1
        links = payload.get("_links", {})
        next_link = links.get("next") if isinstance(links, dict) else None

        if isinstance(next_link, dict):
            next_url = next_link.get("href")
        elif isinstance(next_link, str):
            next_url = next_link
        else:
            next_url = None

        if next_url and next_url == response.url:
            pagination_note = "The API returned a repeated pagination link."
            break

        url = next_url
        params = None

    records = list(found.values())
    complete = expected == 0 or len(records) >= expected
    if url and pages >= 100:
        pagination_note = "The 100-page safety limit was reached; retrieved data may be incomplete."

    return records, expected, complete, pagination_note


def to_row(machine):
    """Extract address fields for every machine; coordinates are optional."""
    address = machine.get("address") or {}
    location = machine.get("location") or []
    latitude = None
    longitude = None

    if isinstance(location, (list, tuple)) and len(location) >= 2:
        try:
            lat = float(location[0])
            lon = float(location[1])
            if -90 <= lat <= 90 and -180 <= lon <= 180:
                latitude, longitude = lat, lon
        except (TypeError, ValueError):
            pass

    return {
        "APM_ID": machine.get("id"),
        "Name": machine.get("name"),
        "Street": address.get("street"),
        "Building": address.get("building_no"),
        "Town_City": address.get("city"),
        "API_Province": address.get("province"),
        "Postcode": address.get("post_code"),
        "Latitude": latitude,
        "Longitude": longitude,
        "Status": machine.get("status"),
        "Location_Type": machine.get("location_type"),
        "Machine_Type": machine.get("type"),
        "Functions": ", ".join(machine.get("functions") or []),
    }


with st.spinner("Retrieving InPost machine locations…"):
    try:
        machines, total_count, complete, pagination_note = load_machines()
    except requests.RequestException as exc:
        st.error(f"Could not retrieve machine data: {exc}")
        st.stop()
    except (ValueError, TypeError) as exc:
        st.error(f"Unexpected API response: {exc}")
        st.stop()

df = pd.DataFrame([to_row(machine) for machine in machines])
if df.empty:
    st.warning("No machine records were returned by the API.")
    st.stop()

# Derive province choices from unique address.province values in machine records.
province_names = sorted(
    {
        str(address.get("province")).strip()
        for machine in machines
        for address in [machine.get("address") or {}]
        if isinstance(address, dict)
        and address.get("province") is not None
        and str(address.get("province")).strip()
    },
    key=str.casefold,
)

if not province_names:
    st.error("No province values were supplied in the machine address records.")
    st.stop()

with st.sidebar:
    st.header("Explore locations")
    selected_province = st.selectbox("Province", province_names)

    province_df = df[
        df["API_Province"].fillna("").astype(str).str.strip().str.casefold()
        == selected_province.casefold()
    ].copy()

    city_names = sorted(
        province_df["Town_City"].dropna().astype(str).str.strip()
        .loc[lambda values: values.ne("")].unique(),
        key=str.casefold,
    )
    selected_city = st.selectbox("Town/city", ["All towns/cities"] + city_names)
    status_filter = st.selectbox("Machine status", ["Operating", "All statuses", "NonOperating"])

selected_df = province_df.copy()
if selected_city != "All towns/cities":
    selected_df = selected_df[
        selected_df["Town_City"].fillna("").astype(str).str.strip().str.casefold()
        == selected_city.casefold()
    ].copy()

if status_filter != "All statuses":
    selected_df = selected_df[
        selected_df["Status"].fillna("").astype(str).str.casefold()
        == status_filter.casefold()
    ].copy()

heading = selected_province if selected_city == "All towns/cities" else f"{selected_city}, {selected_province}"
st.header(heading)
st.caption("Map markers show the actual postcode supplied in each InPost machine address record. Select a marker to view its details.")

if not complete:
    st.warning(f"The API reports {total_count:,} machines, but {len(machines):,} unique records were retrieved. Results may be incomplete.")
if pagination_note:
    st.warning(pagination_note)

a, b, c = st.columns(3)
a.metric("Machine records", f"{len(selected_df):,}")
b.metric("Unique postcodes", f"{selected_df['Postcode'].dropna().nunique():,}")
c.metric("Towns/cities represented", f"{selected_df['Town_City'].dropna().nunique():,}")

# Keep all records in the table; map only records with valid coordinates.
map_df = selected_df.dropna(subset=["Latitude", "Longitude"]).copy()
if map_df.empty:
    st.info("No records with valid coordinates are available to map for this selection.")
else:
    centre = [map_df["Latitude"].mean(), map_df["Longitude"].mean()]
    zoom = 11 if selected_city != "All towns/cities" else 7
    map_obj = folium.Map(location=centre, zoom_start=zoom, control_scale=True)

    for row in map_df.itertuples(index=False):
        postcode = html.escape(str(row.Postcode)) if pd.notna(row.Postcode) else "Not supplied"
        locker_name = html.escape(str(row.Name)) if pd.notna(row.Name) else "InPost Locker"
        town_city = html.escape(str(row.Town_City)) if pd.notna(row.Town_City) else ""
        status = html.escape(str(row.Status)) if pd.notna(row.Status) else "Unknown"

        locker_id = html.escape(str(row.APM_ID)) if pd.notna(row.APM_ID) else "Not supplied"

        # Show the postcode first and the locker ID exactly once.
        popup = (
            f"<b>POSTCODE: {postcode}</b><br>"
            f"Locker ID: {locker_id}<br>"
            f"{locker_name}<br>"
            f"Town/city: {town_city}<br>"
            f"Status: {status}"
        )

        folium.Marker(
            [row.Latitude, row.Longitude],
            tooltip=postcode,
            popup=folium.Popup(popup, max_width=320),
            icon=folium.Icon(
                color="green" if str(row.Status).casefold() == "operating" else "gray",
                icon="inbox",
                prefix="fa",
            ),
        ).add_to(map_obj)

    st_folium(map_obj, use_container_width=True, height=600)

st.subheader(f"Locker postcode register — {heading}")
columns = [
    "APM_ID", "Name", "Street", "Building", "Town_City", "API_Province",
    "Postcode", "Latitude", "Longitude", "Status", "Location_Type",
]
st.dataframe(
    selected_df[columns].sort_values(["Town_City", "Postcode", "Name"], na_position="last"),
    use_container_width=True,
    hide_index=True,
)

csv_name = (
    f"inpost_{selected_province.lower().replace(' ', '_')}"
    if selected_city == "All towns/cities"
    else f"inpost_{selected_city.lower().replace(' ', '_')}"
)
st.download_button(
    "Download selected records as CSV",
    selected_df.to_csv(index=False).encode("utf-8"),
    file_name=f"{csv_name}.csv",
    mime="text/csv",
)

with st.expander("Data coverage and interpretation"):
    st.markdown(
        "- Province choices are distinct values extracted from machine address.province fields.\n"
        "- Town/city choices are distinct address.city values within the selected province.\n"
        "- Each map popup starts with the actual address.post_code value returned by the API.\n"
        "- Each popup displays the locker ID once, immediately after the postcode.\n"
        "- All matching records remain in the table, including records without coordinates; only valid coordinates are mapped.\n"
        "- Multiple lockers may share a postcode, so machine-record and unique-postcode counts can differ.\n"
        "- The API type field is retained as source data; its meaning has not been established here."
    )

st.caption(f"Live source: {API} | Data cache: 15 minutes")
