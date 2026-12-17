"""InPost UK province explorer — Streamlit Cloud compatible."""

import folium
import pandas as pd
import requests
import streamlit as st
from streamlit_folium import st_folium

API = "https://api-uk.easypack24.net/v4"
TIMEOUT = 30

st.set_page_config(page_title="InPost UK Province Postcode Explorer", page_icon="📦", layout="wide")
st.title("InPost UK — Province Postcode Explorer")
st.caption("Select a province to study the parcel locker locations and postcodes recorded by InPost.")

@st.cache_data(ttl=3600, show_spinner=False)
def load_provinces():
    r = requests.get(f"{API}/provinces", timeout=TIMEOUT)
    r.raise_for_status()
    data = r.json()
    provinces = data.get("_embedded", {}).get("provinces", [])
    if not isinstance(provinces, list):
        raise ValueError("The API did not return the expected provinces list.")
    return provinces

@st.cache_data(ttl=900, show_spinner=False)
def load_machines():
    """Fetch machines and follow a server-provided next link where available."""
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
            url = next_link.get("href")
        elif isinstance(next_link, str):
            url = next_link
        else:
            url = None
        params = None
        if url and pages > 1 and url == response.url:
            pagination_note = "The API returned a repeated pagination link."
            break

    records = list(found.values())
    complete = expected == 0 or len(records) >= expected
    return records, expected, complete, pagination_note

def to_row(machine):
    address = machine.get("address") or {}
    location = machine.get("location") or []
    if not isinstance(location, (list, tuple)) or len(location) < 2:
        return None
    try:
        lat, lon = float(location[0]), float(location[1])
    except (TypeError, ValueError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return {
        "APM_ID": machine.get("id"),
        "Name": machine.get("name"),
        "Street": address.get("street"),
        "Building": address.get("building_no"),
        "Town_City": address.get("city"),
        "API_Province": address.get("province"),
        "Postcode": address.get("post_code"),
        "Latitude": lat,
        "Longitude": lon,
        "Status": machine.get("status"),
        "Location_Type": machine.get("location_type"),
        "Machine_Type": machine.get("type"),
        "Functions": ", ".join(machine.get("functions") or []),
    }

try:
    provinces = load_provinces()
except (requests.RequestException, ValueError) as exc:
    st.error(f"Could not load province data: {exc}")
    st.stop()

province_names = sorted({p["name"] for p in provinces if p.get("name")}, key=str.casefold)
selected = st.selectbox("Choose a province to study", province_names)
province_record = next((p for p in provinces if p.get("name") == selected), {})
city_names = {
    str(city).strip().casefold()
    for city in (province_record.get("cities") or [])
    if city and str(city).strip()
}
st.header(f"Province study: {selected}")
st.caption("The map points represent InPost machine records matched to the selected province's city/town list. Select a point to reveal its postcode.")

with st.sidebar:
    st.header("Filters")
    status_filter = st.selectbox("Machine status", ["Operating", "All statuses", "NonOperating"])

with st.spinner("Retrieving InPost machine locations…"):
    try:
        machines, total_count, complete, pagination_note = load_machines()
    except requests.RequestException as exc:
        st.error(f"Could not retrieve machine data: {exc}")
        st.stop()
    except (ValueError, TypeError) as exc:
        st.error(f"Unexpected API response: {exc}")
        st.stop()

rows = [row for machine in machines if (row := to_row(machine))]
df = pd.DataFrame(rows)
if df.empty:
    st.warning("No machine records with valid coordinates were returned.")
    st.stop()

selected_df = df[
    df["Town_City"].fillna("").astype(str).str.strip().str.casefold().isin(city_names)
].copy()

if status_filter != "All statuses":
    selected_df = selected_df[
        selected_df["Status"].fillna("").astype(str).str.casefold() == status_filter.casefold()
    ]

if not complete:
    st.warning(
        f"The API reports {total_count:,} machines, but {len(machines):,} unique records "
        "were retrieved. This province result may be incomplete; do not treat it as a "
        "complete register."
    )
if pagination_note:
    st.warning(pagination_note)

a, b, c = st.columns(3)
a.metric("Selected province", selected)
b.metric("Matching machine records", f"{len(selected_df):,}")
c.metric("Cities/towns in province list", f"{len(city_names):,}")

if selected_df.empty:
    st.info("No retrieved machine records matched the selected province's city/town list.")
else:
    centre = [selected_df["Latitude"].mean(), selected_df["Longitude"].mean()]
    map_obj = folium.Map(location=centre, zoom_start=8, control_scale=True)
    for row in selected_df.itertuples(index=False):
        popup = (
            f"<b>{row.Name or row.APM_ID}</b><br>"
            f"<b>POSTCODE: {row.Postcode or 'Not supplied by API'}</b><br>"
            f"Town/city: {row.Town_City or ''}<br>"
            f"Locker ID: {row.APM_ID}<br>Status: {row.Status or ''}"
        )
        folium.Marker(
            [row.Latitude, row.Longitude],
            tooltip=str(row.Name or row.APM_ID),
            popup=folium.Popup(popup, max_width=320),
            icon=folium.Icon(
                color="green" if str(row.Status).casefold() == "operating" else "gray",
                icon="inbox",
                prefix="fa",
            ),
        ).add_to(map_obj)
    st_folium(map_obj, use_container_width=True, height=600)

st.subheader(f"Locker postcodes — {selected}")
columns = [
    "APM_ID", "Name", "Street", "Building", "Town_City", "API_Province",
    "Postcode", "Latitude", "Longitude", "Status", "Location_Type",
]
st.dataframe(
    selected_df[columns].sort_values(["Town_City", "Name"], na_position="last"),
    use_container_width=True,
    hide_index=True,
)
st.download_button(
    "Download selected province as CSV",
    selected_df.to_csv(index=False).encode("utf-8"),
    file_name=f"inpost_{selected.lower().replace(' ', '_')}.csv",
    mime="text/csv",
)

with st.expander("Data coverage and interpretation"):
    st.markdown(
        "- Province names and city/town lists come from the InPost `/provinces` endpoint.\n"
        "- Machine records come from `/machines` and are matched against the selected "
        "province's API-provided city list.\n"
        "- The original machine `address.province` value is retained; no local-authority "
        "or county conversion is attempted.\n"
        "- Coordinates are interpreted as `[latitude, longitude]`, as checked against "
        "a sample API record.\n"
        "- The meaning of the API `type` code has not been established, so it is shown "
        "as a source field and is not used as a filter.\n"
        "- Confirm that `/machines` contains only the intended APM population before "
        "treating the results as a definitive APM register."
    )

st.caption(f"Live source: {API} | Province cache: 1 hour | Machine cache: 15 minutes")
