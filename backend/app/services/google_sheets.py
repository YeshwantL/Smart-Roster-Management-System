import json
import os
from typing import Any

from app.services.reporting import RosterReport, google_sheets_values

SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets"
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.file"


class GoogleSheetsExportError(RuntimeError):
    def __init__(self, message: str, status_code: int = 503) -> None:
        self.status_code = status_code
        super().__init__(message)


def _service_account_credentials() -> Any:
    credentials_json = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    credentials_file = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "").strip()
    if not credentials_json and not credentials_file:
        raise GoogleSheetsExportError(
            "Google Sheets is not configured. Set GOOGLE_SERVICE_ACCOUNT_JSON "
            "or GOOGLE_SERVICE_ACCOUNT_FILE."
        )

    try:
        from google.auth.exceptions import GoogleAuthError
        from google.oauth2.service_account import Credentials

        if credentials_json:
            info = json.loads(credentials_json)
            if not isinstance(info, dict):
                raise ValueError("Service account JSON must be an object.")
            return Credentials.from_service_account_info(
                info,
                scopes=[SHEETS_SCOPE, DRIVE_SCOPE],
            )
        return Credentials.from_service_account_file(
            credentials_file,
            scopes=[SHEETS_SCOPE, DRIVE_SCOPE],
        )
    except ImportError as exc:
        raise GoogleSheetsExportError(
            "Google Sheets libraries are unavailable. Install backend requirements."
        ) from exc
    except (OSError, ValueError, GoogleAuthError) as exc:
        raise GoogleSheetsExportError(
            "Google service-account credentials are invalid or unreadable."
        ) from exc


def _build_sheets_service(credentials: Any) -> Any:
    from googleapiclient.discovery import build

    return build("sheets", "v4", credentials=credentials, cache_discovery=False)


def _build_drive_service(credentials: Any) -> Any:
    from googleapiclient.discovery import build

    return build("drive", "v3", credentials=credentials, cache_discovery=False)


def _translate_api_error(exc: Exception) -> GoogleSheetsExportError:
    status_code = getattr(getattr(exc, "resp", None), "status", None)
    if status_code == 401:
        return GoogleSheetsExportError(
            "Google rejected the service-account credentials. Check the key and "
            "service-account status.",
            502,
        )
    if status_code == 403:
        return GoogleSheetsExportError(
            "Google permission denied. Confirm the Sheets and Drive APIs are "
            "enabled and the service account can create and share spreadsheets.",
            403,
        )
    if status_code == 404:
        return GoogleSheetsExportError(
            "Google Sheets could not find the requested spreadsheet.",
            502,
        )
    if isinstance(status_code, int) and (status_code == 429 or status_code >= 500):
        return GoogleSheetsExportError(
            "Google Sheets is temporarily unavailable. Try the export again later.",
            502,
        )
    return GoogleSheetsExportError(
        "Google Sheets API request failed. Check the Google API configuration.",
        502,
    )


def export_to_google_sheets(
    report: RosterReport,
    share_with_email: str,
) -> dict[str, str]:
    credentials = _service_account_credentials()
    try:
        from google.auth.exceptions import GoogleAuthError
        from googleapiclient.errors import HttpError
        import httplib2
    except ImportError as exc:
        raise GoogleSheetsExportError(
            "Google Sheets libraries are unavailable. Install backend requirements."
        ) from exc
    title = (
        f"DataStraw Roster {report.roster.year}-{report.roster.month:02d} "
        f"v{report.roster.version_number} ({report.view.title()})"
    )
    sheet_titles = [sheet_name for sheet_name, _ in report.sheets]
    try:
        service = _build_sheets_service(credentials)
        drive_service = _build_drive_service(credentials)
        created = (
            service.spreadsheets()
            .create(
                body={
                    "properties": {"title": title},
                    "sheets": [
                        {"properties": {"title": sheet_title}}
                        for sheet_title in sheet_titles
                    ],
                },
                fields="spreadsheetId,spreadsheetUrl",
            )
            .execute()
        )
        spreadsheet_id = created.get("spreadsheetId")
        spreadsheet_url = created.get("spreadsheetUrl")
        if not spreadsheet_id or not spreadsheet_url:
            raise GoogleSheetsExportError(
                "Google Sheets created an incomplete spreadsheet response.",
                502,
            )
        (
            service.spreadsheets()
            .values()
            .batchUpdate(
                spreadsheetId=spreadsheet_id,
                body={
                    "valueInputOption": "RAW",
                    "data": google_sheets_values(report),
                },
            )
            .execute()
        )
        (
            drive_service.permissions()
            .create(
                fileId=spreadsheet_id,
                body={
                    "type": "user",
                    "role": "reader",
                    "emailAddress": share_with_email,
                },
                sendNotificationEmail=False,
                fields="id",
            )
            .execute()
        )
    except GoogleSheetsExportError:
        raise
    except HttpError as exc:
        raise _translate_api_error(exc) from exc
    except (httplib2.HttpLib2Error, OSError, TimeoutError) as exc:
        raise GoogleSheetsExportError(
            "Could not connect to Google Sheets. Check network access and try again.",
            502,
        ) from exc
    except GoogleAuthError as exc:
        raise GoogleSheetsExportError(
            "Google could not authenticate this service account. Check its credentials.",
            502,
        ) from exc

    return {
        "spreadsheet_id": spreadsheet_id,
        "spreadsheet_url": spreadsheet_url,
        "title": title,
    }
