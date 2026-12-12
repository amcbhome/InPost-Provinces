    except (requests.RequestException, ValueError) as exc:
        st.error(f"Could not load province data: {exc}")
        st.stop()

    names = sorted({p["name"] for p in provinces if p.get("name")}, key=str.casefold)
    selected = st.selectbox("Select province to analyse", names)
    province_record = next((p for p in provinces if p.get("name") == selected), {})
    city_names = {
        str(city).strip().casefold()
        for city in (province_record.get("cities") or [])
        if city and str(city).strip()
    }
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
            f"ID: {row.APM_ID}<br>Town/city: {row.Town_City or ''}<br>"
            f"API province: {row.API_Province or ''}<br>"
            f"Postcode: {row.Postcode or ''}<br>Status: {row.Status or ''}"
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

st.subheader("Machine records")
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
