"""
Shared Google Sheets Authentication Module

Credentials stored in the same directory as this file.

Usage:
    from google_auth import get_sheets_service
"""

import os
from pathlib import Path
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = [
    'https://www.googleapis.com/auth/spreadsheets',
]  # changing this → delete token.json and log in again

# Credentials in the same dir as this file
REPO_ROOT = Path(__file__).parent
CREDENTIALS_FILE = REPO_ROOT / 'credentials.json'
TOKEN_FILE = REPO_ROOT / 'token.json'


def get_credentials():
    """Get valid Google API credentials (refresh or browser auth as needed)."""
    creds = None

    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            print("Refreshing expired token...")
            creds.refresh(Request())
        else:
            if not CREDENTIALS_FILE.exists():
                raise FileNotFoundError(
                    f"credentials.json not found at {CREDENTIALS_FILE}\n"
                    "Download from Google Cloud Console -> APIs & Services -> Credentials"
                )
            print("Opening browser for Google authentication...")
            flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_FILE), SCOPES)
            creds = flow.run_local_server(port=0)

        with open(TOKEN_FILE, 'w') as token:
            token.write(creds.to_json())
            print(f"Token saved to {TOKEN_FILE}")

    return creds


def get_sheets_service():
    """Get an authenticated Google Sheets API service."""
    return build('sheets', 'v4', credentials=get_credentials())


def get_drive_service():
    """Get an authenticated Google Drive API service."""
    return build('drive', 'v3', credentials=get_credentials())


if __name__ == '__main__':
    print("Testing Google Sheets authentication...")
    try:
        get_sheets_service()
        print("Authentication successful!")
    except Exception as e:
        print(f"Failed: {e}")
