# Golden Bridge Strategies · GTM Data Query

Customer-facing GTM intelligence portal for California public-sector procurement analysis. The app lets authorized users view vendor-specific opportunity data, agency spend signals, renewal timing, AI-generated agency analysis, and GTM battlecards.

This repository is intended to be deployed as a private/customer-access web app. Users should be given logins by Golden Bridge Strategies only. There is no public self-signup flow.

---

## What the app does

GTM Data Query helps vendor teams prioritize public-sector accounts using:

- Five years of procurement spend history
- Customer, competitor, and complementary spend categories
- Renewal timing and contract-window estimates
- Agency-level detail views
- AI-assisted agency analysis
- GTM reports, battlecards, and meeting report cards
- Vendor-specific workspaces for Fortinet, Commvault, Tricentis, Datadog, and Horizon3

---

## Login model

The app supports two authentication modes.

### Recommended: user-account mode

When `users.json` exists, the app uses individual username/password accounts.

Each user has:

- `username`
- hashed password
- role
- display name
- optional login metadata

Users **cannot create their own accounts** from the website. Accounts are created only by the project owner/admin using `manage_users.py`.

### Legacy mode

If `users.json` does **not** exist, the app falls back to shared role passwords from environment variables such as:

- `FORTINET_PASSWORD`
- `COMMVAULT_PASSWORD`
- `TRICENTIS_PASSWORD`
- `DATADOG_PASSWORD`
- `HORIZON3_PASSWORD`
- `GBS_PASSWORD`

For customer access, do **not** rely on legacy mode. Create `users.json` and use individual accounts.

---

## User roles

| Role | Access |
|---|---|
| `admin` | All vendor workspaces plus admin actions |
| `fortinet_only` | Fortinet only |
| `commvault_only` | Commvault only |
| `tricentis_only` | Tricentis only |
| `datadog_only` | Datadog only |
| `horizon3_only` | Horizon3 only |

Admin users can access all vendor tabs and admin-only actions. Vendor-only users should only receive access to the vendor workspace assigned to their role.

---

## Creating logins

Use the included management script.

### Add a user

```bash
python manage_users.py add fortinet_rep --role fortinet_only --name "Fortinet Rep"
```

The script will securely prompt you for a password.

You can also pass a password directly, though this is less secure because it may appear in shell history:

```bash
python manage_users.py add fortinet_rep --role fortinet_only --name "Fortinet Rep" --password "use-a-strong-password"
```

### List users

```bash
python manage_users.py list
```

### Reset a password

```bash
python manage_users.py reset fortinet_rep
```

### Remove a user

```bash
python manage_users.py remove fortinet_rep
```

Removing a user prevents future logins. Existing in-memory sessions may remain valid until the app process restarts or the session expires.

---

## Important security files

Never commit these files to GitHub:

```text
.env
users.json
token_usage.jsonl
.usage_email_state
chroma_db/
data/
```

`users.json` contains password hashes. It is safer than storing plain passwords, but it should still be treated as private.

Add these files to `.gitignore`.

---

## Recommended customer access workflow

1. Deploy the app.
2. Create `users.json` with one account per customer/user.
3. Assign each user the correct vendor-only role.
4. Send the customer:
   - app URL
   - username
   - temporary password
5. Ask them to confirm access.
6. Reset or remove the account when access should end.

Do not add a “Create account” or “Sign up” button to the frontend unless you also build a proper admin approval flow.

---

## Local setup

Install dependencies:

```bash
pip install -r requirements.txt
```

Create environment variables in `.env`:

```bash
GOOGLE_API_KEY=your_google_api_key
SMTP_USER=your_email@example.com
SMTP_PASS=your_email_app_password
USAGE_EMAIL_TO=kobe@goldenbridgestrategies.com
```

Create at least one admin user:

```bash
python manage_users.py add admin --role admin --name "GBS Admin"
```

Then run the app using your FastAPI/Docker entrypoint.

---

## Render deployment

The included `render.yaml` is configured for a Render web service using Docker. Required environment variables should be set in the Render dashboard, not committed to GitHub.

Required/optional variables:

| Variable | Purpose |
|---|---|
| `GOOGLE_API_KEY` | Gemini/Google AI generation |
| `SMTP_USER` | Email sender for usage reports |
| `SMTP_PASS` | Email app password |
| `USAGE_EMAIL_TO` | Recipient for daily usage summaries |

After deployment, make sure `users.json` exists in the deployed environment before giving customer access. If the deployed filesystem is ephemeral, create users through your build/deploy process or mount/persist the file another way.

---

## Data and privacy notes

The underlying procurement data may come from public records, but the cleaned mappings, scoring logic, vendor categorization, battlecards, and UI are Golden Bridge Strategies work product.

Do not commit:

- internal Excel workbooks
- raw vendor extracts
- private customer notes
- API keys
- user accounts
- generated usage logs
- local vector databases

---

## Access policy

This app is intended for authorized Golden Bridge Strategies users and approved customer/vendor partners only.

Users may view the workspace assigned to their login. They should not be able to register themselves, change their own role, or create accounts for others.

Account creation and deletion should remain an internal admin process.
