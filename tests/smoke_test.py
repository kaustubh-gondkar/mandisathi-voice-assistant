"""Optional live Agmarknet smoke check; not run during pytest collection."""


def main() -> None:
    import os

    import httpx
    from dotenv import load_dotenv

    load_dotenv()
    api_key = os.environ.get("DATA_GOV_API_KEY")
    if not api_key:
        raise SystemExit("Set DATA_GOV_API_KEY to run the live smoke check.")

    url = "https://api.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070"
    params = {
        "api-key": api_key,
        "format": "json",
        "limit": 100,
        "filters[state.keyword]": "Maharashtra",
    }
    response = httpx.get(
        url,
        params=params,
        headers={"accept": "application/json", "User-Agent": "MandiSathi/1.0"},
        timeout=10,
    )
    response.raise_for_status()
    payload = response.json()
    print("Total available:", payload.get("total"))
    print("Returned now:", len(payload.get("records", [])))


if __name__ == "__main__":
    main()
