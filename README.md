# InPost UK — APM Province Explorer

Streamlit app to explore InPost UK machine locations by the province and
city/town classifications supplied by InPost's API.

## Features
- Province dropdown populated from `/v4/provinces`.
- Matching against the selected province's API-provided city/town list.
- Interactive map and records table.
- CSV export for the selected province.
- Warning when the API's `total_count` indicates that the retrieved dataset
  may be incomplete.

## Data endpoints
- Provinces: https://api-uk.easypack24.net/v4/provinces
- Machines: https://api-uk.easypack24.net/v4/machines

The app retrieves data live. It does not commit a stale or unverified UK-wide
machine dump to the repository.

## Data interpretation and limitations
- The API's own province and city/town classifications are used as supplied.
  They are not converted into Scottish local-authority boundaries.
- The original machine `address.province` value is retained in `API_Province`.
- The API `location` array is interpreted as `[latitude, longitude]`, based
  on inspection of a sample record.
- The meaning of the API `type` code has not been verified; it is displayed
  but not used to classify APMs.
- The app follows a server-provided `next` pagination link if present. If the
  retrieved unique record count is below `total_count`, it warns that results
  may be incomplete.
- Confirm that the `/machines` endpoint contains only the intended APM
  population before treating the output as a definitive APM register.

## Run locally
Python 3.10 or newer is recommended.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

## Deploy
Push the repository to GitHub, then create a Streamlit Community Cloud app
from the repository and set the main file path to `app.py`.

## Repository structure
```text
InPost-Stirling/
├── app.py
├── requirements.txt
├── README.md
├── .gitignore
└── data/
    ├── README.md
    └── .gitkeep
```
