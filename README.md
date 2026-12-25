# MailPilot

MailPilot is a Streamlit app for managing contacts, sending individually addressed Gmail campaign messages, tracking job applications, and keeping a private professional profile. Gmail access uses Google OAuth; the app never asks for Gmail passwords and never uses CC/BCC for campaigns.

## What you need

- Python 3.12 recommended (Python 3.11+ is expected to work)
- Git, if cloning the source repository
- A Google account and a Google Cloud project with the Gmail API enabled
- A Google OAuth 2.0 client configured as a Web application

To deploy the app for access over the internet, also use an approved hosting provider and managed PostgreSQL database. See [DEPLOYMENT.md](./DEPLOYMENT.md). Do not upload company-owned code or data to an unapproved service.

## Use a private GitLab project on another computer

1. In GitLab, create a **private** blank project (for example, `mailpilot`). Do
   not initialize it with a README, license, or `.gitignore`.
2. On this computer, add the GitLab project as a remote and push the current
   `main` branch. Replace the URL with the SSH or HTTPS clone URL shown by
   GitLab:

   ```shell
   git remote add gitlab <your-gitlab-clone-url>
   git push -u gitlab main
   ```

   This repository already has an `origin` remote; adding `gitlab` keeps it
   unchanged. Authenticate through your GitLab SSH key or Git Credential
   Manager. Never put a password or access token in the remote URL.
3. On the other computer, install Git and Python 3.12, then clone the GitLab
   project and follow the setup steps below:

   ```shell
   git clone <your-gitlab-clone-url>
   cd <your-project-folder>
   ```

GitLab runs the test suite on each push using `.gitlab-ci.yml`. The pipeline
does not need Gmail credentials and uses mocked email sending in tests.

Each computer is a separate local installation: your `.env`, SQLite database,
saved Gmail connection, and uploaded resume files are not included in Git and
will not automatically sync. Configure OAuth and a Fernet key separately on
each computer. If you need the same records from multiple computers, use a
hosted deployment with a shared PostgreSQL database instead; see
[DEPLOYMENT.md](./DEPLOYMENT.md). Do not copy secrets or private data into the
GitLab project.

## Get the source

Clone the repository from its approved location, or extract an approved source archive. For Git:

```shell
git clone <repository-url>
cd Switch
```

Replace `<repository-url>` with the URL provided by the repository owner. Do not copy `.env`, database files, or credentials from another person's machine.

## Install and configure

### Windows PowerShell

From the project directory:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Generate a Fernet encryption key:

```powershell
.\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

### macOS or Linux

From the project directory:

```shell
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
cp .env.example .env
```

Generate a Fernet encryption key:

```shell
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

### Configure `.env`

Open the newly created `.env` file and set:

```dotenv
GOOGLE_CLIENT_ID=your-oauth-client-id
GOOGLE_CLIENT_SECRET=your-oauth-client-secret
GOOGLE_REDIRECT_URI=http://localhost:8501
CREDENTIAL_ENCRYPTION_KEY=your-generated-fernet-key
```

For local use, leave `MAILPILOT_DATABASE_URL` empty to use SQLite at `data/mailpilot.sqlite3`. Keep `.env`, database files, and backups private. Never commit them to Git.

## Configure Google OAuth

1. In Google Cloud Console, select or create a project and enable the Gmail API.
2. Configure the OAuth consent screen. While the app is in Testing mode, add each Google account that will use it as a test user.
3. Create an OAuth client ID with application type **Web application**.
4. Add `http://localhost:8501` as an authorized redirect URI. It must match `GOOGLE_REDIRECT_URI` exactly.
5. Put the client ID and secret in `.env`.

MailPilot requests the `gmail.send`, `gmail.metadata`, and `userinfo.email` scopes. Gmail metadata is used only to reconcile the unique Message-ID of an uncertain send against the Sent folder; message bodies are not fetched. Google may require app verification before unrestricted public use.

## Run the app

Windows:

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

macOS or Linux (with the virtual environment activated):

```shell
python -m streamlit run app.py
```

Open the local URL printed by Streamlit, normally `http://localhost:8501`, then connect the Google account you configured as an OAuth test user.

## Use MailPilot

1. Connect Gmail using **Gmail account**.
2. Import a `.csv` or `.xlsx` contact list, or paste addresses; review validation and duplicate results.
3. Compose and review a campaign. MailPilot sends each recipient a separate message using the same subject and body. Optionally select a saved resume to attach it to every campaign email and the test email; upload resumes under **My Profile**. Newly saved templates retain the campaign name, subject, body, selected resume, and message delay.
4. Optionally send a test message to your connected account.
5. Create a draft and explicitly approve it in **Sending center** before sending.
6. Monitor campaign progress and export reports from **Campaign history**.

Campaign sending uses the connected Gmail account and is subject to Google's limits. A network interruption can leave a send uncertain; these messages are not retried automatically. Reconcile uncertain sends against Gmail before deciding what to do. Only contact recipients you are authorized to email.

The **My Profile** page can extract details from PDF, DOCX, and TXT resumes for review. **My Applications** creates editable drafts and stores application details; it does not submit applications or send email.

## Data, database, and migration

- By default, data is stored in the local SQLite database `data/mailpilot.sqlite3`. This is suitable for local, single-host use only. Keep the database on private, encrypted storage and back it up securely.
- Resume file contents are stored locally under `data/resumes`. They are not served through public URLs. A host with temporary storage can lose these files after a restart or redeploy.
- For a shared deployment, use managed PostgreSQL and set `MAILPILOT_DATABASE_URL`. The app requires SSL for non-local PostgreSQL connections and does not create PostgreSQL schema during normal startup.
- To initialize a new, empty PostgreSQL database or provision missing schema objects, run `python -m database.migrate --provision` using a schema-owner URL. For an existing PostgreSQL database that needs the profile/application tables, set `MAILPILOT_SCHEMA_DATABASE_URL` to that owner URL for this one-time command. Use a least-privilege runtime role for the deployed app.
- To migrate an existing SQLite database, stop the app, privately back up the SQLite file and encryption key, set `MAILPILOT_DATABASE_URL` to an empty PostgreSQL target, and run `python -m database.migrate`. The migration copies database records and preserves encrypted OAuth credentials; it does not copy resume files from `data/resumes`. Keep the SQLite source unchanged until the target is verified.
- The same `CREDENTIAL_ENCRYPTION_KEY` is required to decrypt saved OAuth credentials after migration. Keep it outside Git and the database. Losing it makes the saved tokens unreadable.

See [DEPLOYMENT.md](./DEPLOYMENT.md) for the Render and managed-PostgreSQL setup. The documented free Render service can sleep and has temporary local storage; its background campaign worker can be interrupted. Render's free PostgreSQL offering expires after 30 days, so the guide uses an external managed PostgreSQL provider. Confirm provider limits and company policy before deploying.

## Security and privacy

- `.env`, `.venv`, local database files, and `data/` should not be committed. `.gitignore` helps with this but does not untrack files that were already committed; review staged files before pushing.
- OAuth tokens are encrypted in SQLite/PostgreSQL using the Fernet key. Contact and recruiter fields are not separately column-encrypted; use provider encryption at rest, limit database access, and secure backups.
- Google OAuth binds a browser session to the verified account. Workspace records are scoped to that account; reconnect the same account to access them.
- Disconnecting Gmail clears saved local credentials and attempts Google token revocation, but preserves workspace records. **Settings & security** can delete workspace data; that action does not disconnect Gmail.
- Never share database URLs, OAuth credentials, encryption keys, resume files, or database contents in public logs, issues, or chat.

## Tests

Tests use temporary SQLite databases and mocked senders; they do not send real email.

Windows:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

macOS or Linux (with the virtual environment activated):

```shell
python -m pytest
```
#   A u t o m a t i o n _ F o r _ J o b _ A p p l i c a t i o n  
 