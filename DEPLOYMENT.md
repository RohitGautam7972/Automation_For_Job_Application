# Free-tier deployment (Render + PostgreSQL)

This config is for a personal, free-tier deployment. Render spins down a free
web service after 15 minutes without inbound traffic, and its local filesystem
is temporary. MailPilot stores resume file contents under `data/resumes`, so
those files can disappear after a restart or redeploy; resume metadata and other
workspace records are stored in PostgreSQL. Campaign sending runs in a
background thread in the web service, so a restart or spin-down can interrupt
an active campaign. Do not rely on this setup for uninterrupted sending or
durable resume-file storage.

Use an external managed PostgreSQL provider (for example, Neon) for persistent
database records. Render's free PostgreSQL databases expire 30 days after
creation. Review [Render's current free-instance limitations](https://render.com/docs/free)
and your database provider's current quotas before deploying.

## 1. Create a PostgreSQL database

Create a managed PostgreSQL database with a provider other than Render's
expiring free PostgreSQL offering (for example, Neon) and copy its connection
URL. Keep the URL private. Use a URL with SSL enabled; MailPilot enforces SSL
for non-local PostgreSQL connections.

Before deploying, prepare the database schema from the repository root in
PowerShell. For a new, empty database:

```powershell
$env:MAILPILOT_DATABASE_URL = "<PostgreSQL connection URL>"
python -m database.migrate --provision
Remove-Item Env:MAILPILOT_DATABASE_URL
```

If you want to migrate the existing local MailPilot database instead, first
stop the local app and make a private backup of `data/mailpilot.sqlite3` and
your `CREDENTIAL_ENCRYPTION_KEY`. Point `MAILPILOT_DATABASE_URL` at an empty
PostgreSQL database, then run:

```powershell
$env:MAILPILOT_DATABASE_URL = "<PostgreSQL connection URL>"
python -m database.migrate
Remove-Item Env:MAILPILOT_DATABASE_URL
```

The migration copies database records, including encrypted Google credentials,
but does not copy resume files from `data/resumes`. Keep the SQLite database,
resume files, and encryption key unchanged until you verify the deployed app.

## 2. Deploy the web service

1. Push this repository to GitHub.
2. In Render, create a new Blueprint deployment from the repository. Render
   reads [`render.yaml`](./render.yaml) and creates a free Python web service.
3. Enter these private environment values when prompted:
   - `MAILPILOT_DATABASE_URL`: the PostgreSQL URL for the runtime app.
   - `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`: your Google OAuth web-client
     credentials.
   - `CREDENTIAL_ENCRYPTION_KEY`: generate a Fernet key locally with
     `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
     Keep the same key for the lifetime of this database.
   - `GOOGLE_REDIRECT_URI`: set this after Render assigns the service URL; it
     must be the exact HTTPS root URL, such as
     `https://<your-service>.onrender.com` (no `/callback` path or trailing slash).
4. Wait for the first deployment, copy the public HTTPS service URL, and set
   `GOOGLE_REDIRECT_URI` to that URL in Render's environment settings. Trigger
   a redeploy if Render does not restart the service after saving the value.

For production hardening, use a PostgreSQL runtime role with only the table and
sequence permissions MailPilot needs; use a schema-owner URL only for the
one-time provisioning or migration step.

## 3. Configure Google OAuth

In Google Cloud Console, open the OAuth 2.0 web client used above:

1. Add the deployed HTTPS root URL as an **Authorized redirect URI**. MailPilot
   uses Streamlit's query parameters at the app root for the OAuth callback; it
   does not use a separate `/callback` route. The URI must match
   `GOOGLE_REDIRECT_URI` exactly.
2. Keep the Gmail API enabled and configure the OAuth consent screen.
3. If the consent screen is in Testing mode, add the Google account(s) that
   will use the app as test users. Making the app usable by unrestricted
   accounts requires completing Google's applicable publishing and verification
   requirements.

Open the deployed URL, sign in with Google, and verify that account access and
PostgreSQL-backed data work before using any real campaign-sending controls.

## Keep secrets and data private

- Never put database URLs, OAuth credentials, or the encryption key in Git,
  `render.yaml`, screenshots, or public issue reports. Enter them only in the
  hosting provider's private environment settings.
- Do not use the free service's local disk as a backup. Keep private backups of
  important database data and the encryption key.
- Free-tier availability, quotas, and behavior can change; confirm current
  provider limits before relying on the service.
