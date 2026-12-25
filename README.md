# Automation For Job Application

A private, account-based job application and Gmail campaign workspace built with **Streamlit**, **SQLite/PostgreSQL**, and the **Gmail API**.

This project helps users manage professional profiles, resumes, recruiter contacts, email campaigns, job applications, follow-ups, and campaign reports. Gmail access uses Google OAuth; the application never asks for a Gmail password.

## Features

- Google OAuth Gmail connection
- Private workspace scoped to the signed-in Google account
- Resume upload and PDF, DOCX, or TXT text extraction
- Professional profile, education, experience, skills, projects, certifications, and preferences
- CSV/XLSX contact imports with validation and duplicate detection
- Application draft and cover-letter preparation
- Campaign templates with resume and delay settings
- Individual Gmail messages with no CC or BCC
- Explicit campaign approval before sending
- Pause, stop, retry, reconciliation, and recipient-level status tracking
- CSV campaign and duplicate reports
- SQLite for local use and PostgreSQL for shared/online deployment
- Fernet encryption for saved OAuth credentials

## Technology

- Python 3.12 or 3.11+
- Streamlit 1.40
- SQLite or PostgreSQL
- Gmail REST API
- Google OAuth 2.0
- Pandas/OpenPyXL
- Cryptography/Fernet
- PyPDF and python-docx
- pytest

## Repository layout

```text
app.py                  Streamlit entry point
components/             UI pages and shared rendering
config/                 Environment configuration
database/               Database models and migration utilities
modules/                Gmail, campaign, profile, security, and parsing logic
services/               Application service layer
tests/                  Unit and Streamlit tests
render.yaml             Render deployment configuration
DEPLOYMENT.md           Detailed deployment and migration guide
```

## Local setup on Windows

### 1. Enter the project

```powershell
cd c:\Users\hp\Downloads\SwitchG_7\SwitchG
```

### 2. Create and activate a virtual environment

Python 3.12 is recommended:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

If activation is blocked by PowerShell policy, run:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

Alternatively, use the virtual environment executable directly:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 3. Create the environment file

```powershell
Copy-Item .env.example .env
```

Generate a Fernet key:

```powershell
.\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Add values to `.env`:

```dotenv
GOOGLE_CLIENT_ID=your-google-oob-or-web-client-id
GOOGLE_CLIENT_SECRET=your-google-client-secret
GOOGLE_REDIRECT_URI=http://localhost:8501
CREDENTIAL_ENCRYPTION_KEY=your-generated-fernet-key
MAILPILOT_DATABASE_PATH=data/mailpilot.sqlite3
MAILPILOT_DATABASE_URL=
MAILPILOT_MAX_UPLOAD_MB=5
MAILPILOT_DEFAULT_DELAY_SECONDS=2
MAILPILOT_MAX_RECIPIENTS=500
```

For local use, leave `MAILPILOT_DATABASE_URL` empty. The app will use SQLite at `data/mailpilot.sqlite3`.

### 4. Configure Google OAuth

1. Open Google Cloud Console.
2. Create or select a Google Cloud project.
3. Enable the Gmail API.
4. Configure the OAuth consent screen.
5. Add test users while the app is in Testing mode.
6. Create an OAuth **Web application** client.
7. Add this authorized redirect URI:

```text
http://localhost:8501
```

The redirect URI must exactly match `GOOGLE_REDIRECT_URI`.

### 5. Run the app

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Open:

```text
http://localhost:8501
```

## Basic workflow

1. Open **Gmail account** and connect with Google.
2. Upload or paste contacts under **Contacts**.
3. Create a profile and upload resumes under **My Profile**.
4. Create application preparation drafts under **My Applications**.
5. Compose and review a campaign.
6. Send a test email if desired.
7. Create a campaign draft and approve it in **Sending center**.
8. Review sent, failed, uncertain, skipped, and pending recipients.
9. Export reports from **Campaign history**.

No contact is authorized by the application. The user is responsible for sending only to authorized recipients and complying with Gmail, privacy, and anti-spam requirements.

## Tests

Run the local test suite:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

Tests use temporary SQLite databases and mocked Gmail senders. They do not send real email.

## Deploy online with Render and PostgreSQL

The repository includes `render.yaml` and a deployment guide in `DEPLOYMENT.md`. This setup provides a public HTTPS URL, but free hosting has limitations: services may sleep, the local disk is temporary, and campaign workers may stop during restarts or inactivity.

### Deployment steps

1. Push the latest code to GitHub.
2. Create a managed PostgreSQL database with SSL support.
3. In Render, select **New > Blueprint** and connect this GitHub repository.
4. Render will create the `mailpilot` web service from `render.yaml`.
5. Set the private environment variables described below.
6. Copy the Render HTTPS service URL.
7. Set the exact URL as `GOOGLE_REDIRECT_URI`.
8. Add the same HTTPS URL to Google Cloud as an authorized redirect URI.
9. Redeploy if the OAuth redirect setting changed.
10. Open the deployed app and complete Google sign-in.

### Required Render environment variables

| Variable | Description |
|---|---|
| `MAILPILOT_DATABASE_URL` | Runtime PostgreSQL connection URL |
| `GOOGLE_CLIENT_ID` | Google OAuth web-client ID |
| `GOOGLE_CLIENT_SECRET` | Google OAuth web-client secret |
| `GOOGLE_REDIRECT_URI` | Exact HTTPS Render URL |
| `CREDENTIAL_ENCRYPTION_KEY` | Existing or newly generated Fernet key |

Generate a Fernet key locally:

```powershell
.\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Do not commit or share the key.

### PostgreSQL provisioning

For a new, empty PostgreSQL database:

```powershell
$env:MAILPILOT_DATABASE_URL = "<PostgreSQL owner or schema-owner URL>"
.\.venv\Scripts\python.exe -m database.migrate --provision
Remove-Item Env:MAILPILOT_DATABASE_URL
```

Then configure Render's runtime app with a least-privilege PostgreSQL URL. Do not expose a schema-owner password as the normal runtime database credential.

### Google Cloud redirect URI

After Render assigns the service URL, add it exactly to the OAuth Web application:

```text
https://your-service-name.onrender.com
```

The OAuth consent screen must also permit the accounts that will use the app. Testing-mode applications require each account to be added as a test user.

## Migrating local SQLite data

Stop the local app before migration. Back up:

- `data/mailpilot.sqlite3`
- `data/resumes/`
- The exact `CREDENTIAL_ENCRYPTION_KEY`

Then run:

```powershell
$env:MAILPILOT_DATABASE_URL = "<empty PostgreSQL target URL>"
.\.venv\Scripts\python.exe -m database.migrate
Remove-Item Env:MAILPILOT_DATABASE_URL
```

Database records and encrypted OAuth credentials are migrated. Resume files are not copied by the migration command and must be backed up separately or re-uploaded.

## Security

- Never commit `.env`, OAuth credentials, database URLs, encryption keys, databases, backups, resumes, or uploaded user data.
- The repository `.gitignore` excludes local secrets and data, but reviewing `git status` before pushing is still required.
- Keep an external, private backup of PostgreSQL data and the Fernet key.
- Losing `CREDENTIAL_ENCRYPTION_KEY` makes saved OAuth credentials unreadable.
- OAuth credentials are encrypted, but contact and application fields require provider-at-rest encryption and restricted database access.
- Gmail quota limits and Google app verification can restrict production sending.
- Background sending is not durable on free hosting. A restart or service sleep can mark interrupted sends uncertain for reconciliation.

## Security incident response

If an OAuth secret, database password, encryption key, or database URL has been exposed:

1. Rotate the Google OAuth client secret.
2. Change the PostgreSQL password.
3. Generate a replacement Fernet key.
4. Update private environment settings.
5. Reconnect Gmail and test access.
6. Review Git history and remove accidentally committed secrets if necessary.

## Troubleshooting

### The app uses PostgreSQL instead of SQLite

Check `.env` and ensure `MAILPILOT_DATABASE_URL` is empty for local SQLite use.

### PostgreSQL password authentication fails

Confirm the username/password, URL encoding, database name, and PostgreSQL service. Use the new password only through private environment configuration.

### Google sign-in fails

Confirm:

- Gmail API is enabled.
- Consent screen is configured.
- The account is a test user if the app is in Testing mode.
- `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` match the OAuth client.
- `GOOGLE_REDIRECT_URI` exactly matches the authorized redirect URI.

### Streamlit starts on a different port

An earlier process may still occupy port 8501. Stop old `streamlit run app.py` processes or specify another port:

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py --server.port 8502
```

## License

Add a license before public distribution if repository usage and redistribution restrictions are required.