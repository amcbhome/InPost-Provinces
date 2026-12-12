from pathlib import Path
import textwrap, zipfile, os

root = Path("/mnt/data/InPost-Stirling")
(root / "data").mkdir(parents=True, exist_ok=True)

app_py = r'''import time
from typing import Any

import folium
import pandas as pd
import requests
import streamlit as st
from streamlit_folium import st_folium

API_BASE = "https://api-uk.easypack24.net/v4"
TIMEOUT = 30
PAGE_LIMIT = 10000

st.set_page_config(
    page_title="InPost APM Province Explorer",
    page_icon="📦",
    layout="wide",
)

st.title("InPost UK — APM Province Explorer")
st.caption(
    "Explore InPost machine locations by the province classifications supplied "
    "by the InPost UK API."
)

@st.cache_data(ttl=60 * 60, show_spinner=False)
def get_provinces() -> list[dict[str, Any]]:
    """Load the province list and its associated city names from InPost."""
    response = requests.get(f"{API_BASE}/provinces", timeout=TIMEOUT)
    response.raise_for_status()
    payload = response.json()
    provinces = payload.get("_embedded", {}).get("provinces", [])
    if not isinstance(provinces, list):
        raise ValueError("Unexpected response: provinces list was not found.")
    return provinces


def get_embedded_machines(payload: dict[str, Any]) -> list[dict[str, Any]]:
    embedded = payload.get("_embedded", {})
    machines = embedded.get("machines", [])
    return machines if isinstance(machines, list) else []


@st.cache_data(ttl=15 * 60, show_spinner=False)
def get_machine_data() -> tuple[list[dict[str, Any]], int, bool, str]:
    """
    Fetch the machine endpoint.

    Follow a server-provided `next` link if the API supplies one. The API has
    previously returned no usable page link, so completeness is checked against
    total_count and reported to the user instead of being assumed.
    """
    session = requests.Session()
    url = f"{API_BASE}/machines"
    params = {"limit": PAGE_LIMIT}
    records: dict[str, dict[str, Any]] = {}
    expected_total = 0
    pages = 0
    last_error = ""

    while url and pages < 100:
        response = session.get(url, params=params if pages == 0 else None, timeout=TIMEOUT)
        response.raise_for_status()
        payload = response.json()
        if pages == 0:
            try:
                expected_total = int(payload.get("total_count", 0))
            except (TypeError, ValueError):
                expected_total = 0

        batch = get_embedded_machines(payload)
        for item in batch:
            machine_id = str(item.get("id") or "")
            if machine_id:
                records[machine_id] = item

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

        # Protect against a malformed API response linking to the same page.
        if url and pages > 1 and url == response.url:
            last_error = "The API returned a repeated pagination link."
            break

    machines = list(records.values())
    complete = expected_total == 0 or len(machines) >= expected_total
    return machines, expected_total, complete, last_error


def machine_to_row(machine: dict[str, Any]) -> dict[str, Any] | None:
    address = machine.get("address") or {}
    location = machine.get("location") or []
    if not isinstance(location, (list, tuple)) or len(location) < 2:
        return None
    try:
        latitude = float(location[0])
        longitude = float(location[1])
    except (TypeError, ValueError):
        return None
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return None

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


with st.sidebar:
    st.header("Explore locations")
    try:
        provinces = get_provinces()
    except (requests.RequestException, ValueError) as exc:
        st.error(f"Could not load InPost provinces: {exc}")
        st.stop()

    province_names = sorted(
        {str(p.get("name")) for p in provinces if p.get("name")},
        key=str.casefold,
    )
    selected_province = st.selectbox("Select province to analyse", province_names)

    selected_record = next(
        (p for p in provinces if p.get("name") == selected_province), {}
    )
    cities = selected_record.get("cities") or []
    city_names = {
        str(city).strip().casefold()
        for city in cities
        if city and str(city).strip()
    }

    status_choice = st.selectbox(
        "Machine status",
        ["All statuses", "Operating", "NonOperating"],
        index=1,
    )
    st.caption(f"{len(cities)} city/town names listed for this province by the API.")

with st.spinner("Retrieving InPost machine locations…"):
    try:
        machines, expected_total, is_complete, pagination_note = get_machine_data()
    except requests.RequestException as exc:
        st.error(f"Could not retrieve InPost machine data: {exc}")
        st.stop()
    except (ValueError, TypeError) as exc:
        st.error(f"Unexpected response from the InPost API: {exc}")
        st.stop()

rows = [row for machine in machines if (row := machine_to_row(machine))]
df = pd.DataFrame(rows)

if df.empty:
    st.warning("The API returned no machine records with usable coordinates.")
    st.stop()

# Use the selected API province's own city list for selection. We retain the
# machine's original API_Province field and do not translate it into local
# authority or county boundaries.
province_df = df[
    df["Town_City"].fillna("").astype(str).str.strip().str.casefold().isin(city_names)
].copy()

if status_choice != "All statuses":
    province_df = province_df[
        province_df["Status"].fillna("").astype(str).str.casefold()
        == status_choice.casefold()
    ]

if not is_complete:
    st.warning(
        f"The API reports {expected_total:,} machines, but this session retrieved "
        f"{len(machines):,} unique records. The map may be incomplete. "
        "The app will not describe this as a complete province register."
    )
if pagination_note:
    st.warning(pagination_note)

c1, c2, c3 = st.columns(3)
c1.metric("Province", selected_province)
c2.metric("APM records with coordinates", f"{len(province_df):,}")
c3.metric("Cities/towns in API province list", f"{len(cities):,}")

if province_df.empty:
    st.info(
        "No machines matched the selected province's city list in the retrieved "
        "API records. This may mean the API's city filter/classification needs "
        "further investigation."
    )
else:
    centre = [
        province_df["Latitude"].mean(),
        province_df["Longitude"].mean(),
    ]
    map_view = folium.Map(location=centre, zoom_start=8, control_scale=True)

    for row in province_df.itertuples(index=False):
        popup_lines = [
            f"<b>{row.Name or row.APM_ID}</b>",
            f"APM ID: {row.APM_ID}",
            f"Town/city: {row.Town_City or 'Not supplied'}",
            f"API province: {row.API_Province or 'Not supplied'}",
            f"Postcode: {row.Postcode or 'Not supplied'}",
            f"Status: {row.Status or 'Not supplied'}",
        ]
        folium.Marker(
            location=[row.Latitude, row.Longitude],
            tooltip=str(row.Name or row.APM_ID),
            popup=folium.Popup("<br>".join(popup_lines), max_width=320),
            icon=folium.Icon(
                color="green" if str(row.Status).casefold() == "operating" else "gray",
                icon="inbox",
                prefix="fa",
            ),
        ).add_to(map_view)

    st_folium(map_view, use_container_width=True, height=600)

st.subheader("APM records")
display_columns = [
    "APM_ID", "Name", "Street", "Building", "Town_City", "API_Province",
    "Postcode", "Latitude", "Longitude", "Status", "Location_Type",
]
st.dataframe(
    province_df[display_columns].sort_values(
        ["Town_City", "Name"], na_position="last"
    ),
    use_container_width=True,
    hide_index=True,
)

csv = province_df.to_csv(index=False).encode("utf-8")
st.download_button(
    "Download selected province as CSV",
    data=csv,
    file_name=f"inpost_{selected_province.lower().replace(' ', '_')}.csv",
    mime="text/csv",
)

with st.expander("Data coverage and interpretation"):
    st.write(
        "- Province names and associated city/town lists come directly from "
        "the InPost `/provinces` endpoint.\n"
        "- Machine records come from the InPost `/machines` endpoint.\n"
        "- The selected province is matched against the API's own city list; "
        "the original machine `address.province` value is preserved.\n"
        "- Coordinates are read from the API `location` array as "
        "[latitude, longitude], as checked against a sample record.\n"
        "- API completeness is checked against `total_count` where available. "
        "If the API does not provide usable pagination and the returned record "
        "count is lower than `total_count`, the app warns that the map is partial.\n"
        "- The API response fields `type` and `functions` are displayed as "
        "source fields; this app does not infer APM eligibility from an "
        "unverified type-code meaning."
    )

st.caption(
    f"Source: {API_BASE} | Last refreshed according to app cache: "
    f"machine data cached for up to 15 minutes; provinces for up to 1 hour."
)
'''

requirements = """streamlit>=1.40,<2
pandas>=2.2,<4
requests>=2.32,<3
folium>=0.18,<1
streamlit-folium>=0.24,<1
"""

readme = """# InPost UK — APM Province Explorer

A Streamlit application for exploring InPost UK machine locations by the province
and city/town classifications supplied by the InPost API.

## Features

- Loads the province list and associated city/town names from the InPost API.
- Lets the user select a province.
- Retrieves machine records and matches them against the selected province's
  API-provided city/town list.
- Maps records with valid coordinates.
- Shows the original API province value and other source fields.
- Allows the selected province's records to be downloaded as CSV.
- Checks the API `total_count` and warns if the retrieved machine list appears
  incomplete.

## Data source

- Provinces: `https://api-uk.easypack24.net/v4/provinces`
- Machines: `https://api-uk.easypack24.net/v4/machines`

The application retrieves data live. It does not require a committed copy of
the full UK machine register.

## Important data notes

1. Province names and city/town lists are treated as the API's own
   classifications. They are not translated into Scottish local-authority
   boundaries or another geography.
2. The machine's original `address.province` field is retained as
   `API_Province`.
3. The API's `location` array is interpreted as `[latitude, longitude]`,
   based on inspection of a sample record.
4. The meaning of the API `type` code has not been established. The app
   therefore displays it but does not use it as an APM filter.
5. The machine endpoint's pagination behaviour needs confirmation. If the API
   returns fewer records than its `total_count` and provides no usable `next`
   link, the app displays a warning. A province map may therefore be partial.
6. The app uses the API `/machines` endpoint as the machine-location source.
   Confirm that this endpoint contains only the intended APM/locker population
   before treating the results as a definitive APM register.

## Run locally

Python 3.10 or newer is recommended.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

## Deploy on Streamlit Community Cloud

1. Push this repository to GitHub.
2. In Streamlit Community Cloud, create an app from the repository.
3. Set the main file path to `app.py`.
4. Deploy. No API key is currently configured in this project.

## Repository layout

```text
InPost-Stirling/
├── app.py
├── requirements.txt
├── README.md
├── .gitignore
└── data/
    └── README.md
```
"""

gitignore = """# Python
__pycache__/
*.py[cod]
*.pyo
.venv/
venv/
.env
.python-version

# Streamlit
.streamlit/secrets.toml

# Local data exports and temporary files
data/*.csv
data/*.json
data/*.xlsx
*.log
.DS_Store
"""

data_readme = """# Data directory

The app currently retrieves province and machine data directly from the InPost
UK API. No live API dump is committed here, so the repository does not contain
a stale or incomplete snapshot presented as a source-of-truth register.

Use the app's **Download selected province as CSV** control to export a
province-level extract when required. Review the API completeness warning
before treating an export as complete.

The `.gitkeep` file preserves this directory in Git.
"""

files = {
    root / "app.py": app_py,
    root / "requirements.txt": requirements,
    root / "README.md": readme,
    root / ".gitignore": gitignore,
    root / "data" / "README.md": data_readme,
    root / "data" / ".gitkeep": "",
}

for path, content in files.items():
    path.write_text(content, encoding="utf-8")

zip_path = Path("/mnt/data/InPost-Stirling-GitHub.zip")
with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
    for path in root.rglob("*"):
        if path.is_file():
            zf.write(path, path.relative_to(root.parent))

print("Created project files:")
for path in files:
    print(path)
print(f"\nZIP: {zip_path}")
