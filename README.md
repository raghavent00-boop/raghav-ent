# Jail Supply App

Internal accounts app for Raghav Enterprises and Rama Enterprises (YCJ / YOJ supply).
Workspaces: Canteen, Gat 1, Gat 2, each with its own database file, plus a read-only Overall view.

- `backend/`: Python 3.12, FastAPI, SQLAlchemy, SQLite
- `frontend/`: React + TypeScript + Vite
- `data/`: the database files (`global.db`, `canteen.db`, `gat1.db`, `gat2.db`), created on first start

## First-time setup (Windows, PowerShell)

Backend. SQLAlchemy is installed without its compiled speed-ups, because Windows Application Control on this laptop blocks its DLLs:

```powershell
cd E:\kunal\app\backend
python -m venv .venv
$env:DISABLE_SQLALCHEMY_CEXT = "1"
.venv\Scripts\python -m pip install --no-binary sqlalchemy -r requirements.txt
```

Frontend:

```powershell
cd E:\kunal\app\frontend
npm install
```

## Run

The easy way: double-click `start.bat` in this folder. It builds the website, starts the server and opens
http://localhost:8000. Keep its black window open while you work; closing it stops the app.

By hand, build the website once (and again after each update to the code):

```powershell
cd E:\kunal\app\frontend; npm run build
```

Then start the server, which serves both the website and its data:

```powershell
cd E:\kunal\app\backend; .venv\Scripts\python -m uvicorn app.main:app --port 8000
```

Open http://localhost:8000. The first visit asks you to create the owner account. The owner adds the other users under Settings → Users.

While changing the code, also run `npm run dev` in `frontend` and open http://localhost:5173 instead: pages reload on
every change, but the offline features (Phase 7) are off there.

Then open **Items → Import rate sheet** and choose a monthly workbook (e.g. `NOV-2026.xlsx`): the app reads its `RATE SHEET 26-28` tab and adds all 392 items with HSN, GST and rates.

Then open **Delivery Challans → Load old workbook** and load each month's workbook (SEP, OCT, NOV-2026.xlsx): its
DRY CANTEEN, WET CANTEEN, RATION and GAT NO.2 sheets become challans in Canteen, Gat 1 and Gat 2, and CC is worked
out from them. Its PAYMENTSHEET (Raghav's and Rama's bank ledgers) and DAILY EXPENSE (petty cash) become entries
in **Cash & Bank**, and each fund's balance is checked against the sheet's. Loading the same file twice is refused.
(Sep–Nov 2026 are already loaded in `data/`, challans and money sheets both.) In Canteen each DC line is dry or wet
(its item's type unless switched), so one DC can carry both; reports and the dashboard count each line under its own.

Money (Phase 3) is shared by all workspaces, like the payment sheets: **Funds** (Raghav bank, Rama bank, petty cash),
**Payment Sheet** (one fund's ledger with running balance), **Payment-Out** (with pending by vendor), **Expenses** and
**Transport**. An entry can be tagged with a workspace. **Purchase Bills** are kept per workspace; each line keeps the
vendor's own item name, which is matched to your items through the vendor-name mapping and flagged when it isn't.
Attached bill photos and PDFs are kept in the database (table `attachments`).

Sales (Phase 4) are per workspace. **Sale Invoices**: tick a month's DCs and the lines fill from their final
quantities (one line per item and rate); each DC goes on one invoice only. The billing party's share (6%) and the
amount to be returned (12%) are worked out per invoice, as on the OVERALL sheet, whose Excel the list exports.
**Payment-In**: a cheque settling invoices less TDS and GST; picking a bank puts the cheque in its Payment Sheet
(leave it blank when the sheet already has it). **Sale Return / Cr. Note**, **Purchase Order** and **Purchase Return /
Dr. Note** (returns cut what the vendor is owed) print like the challans. **Utilities → Export to Vyapar** gives one
Excel per month of sales, sale returns, purchases and purchase returns, one row per item line. Vyapar imports only
items and parties, so the layout is the one Vyapar TaxOne uploads to Tally. Phase 4 only adds tables, so the data in
`data/` keeps working.

Demand orders (Phase 5) are per workspace. First, under **Settings → Email & AI**, the owner enters the business
Gmail address with a Gmail *app password* (Google account → Security → 2-Step Verification → App passwords) and an
AI key, from Groq (console.groq.com) or Vercel AI Gateway (vercel.com → AI Gateway → API Keys; default model
google/gemini-2.5-flash); both are stored in `data/global.db`, never shown again and never written to the
audit log. **Demand Orders → Add Order**: attach the jail's order (photo, PDF or typed text) and press **Read with
AI**; the AI fills the order no, date, jail and lines, matched to your items, and each line gets its item's default
vendor (else whoever supplied it last). Lines the AI is unsure of are orange until you tick or fix them; your picks
teach it how the jail writes each item. Save, then **Email** sends each vendor only its own lines with a PDF
(`<date>_<jail>_<month-year>_<vendor>_<order no>.pdf`). Moving a line to another vendor after sending marks both as
changed: emailing again sends a corrected order to one and a cancellation to the other. A DC carrying the order's
number counts as supply (pending / partly supplied / completed). **Purchase Bills** has the same **Read with AI** for
a vendor's bill. Vendor PDFs are made with fpdf2 (WeasyPrint needs GTK on Windows), so they print English item names.
Phase 5 only adds tables, so the data in `data/` keeps working.

Dashboards and reports (Phase 6) read the monthly sheets' way: **sales** = DC final qty × rate (GST extra),
**purchases** = delivered qty × purchase rate (the sheets' TOTAL PURCHASE), **margin** = rate against purchase rate on
the final qty of lines that have a purchase rate, **CC** = (delivered − accepted) × rate. **Home** shows receivable,
payable, the month's sales by day, purchases, margin, CC pending and the split by jail and type, opening on the newest
month with DCs; **Overall** adds the three workspaces up and writes nothing. **Reports** has 18: sale, purchase, day
book, all transactions, profit and loss, bill-wise profit (per DC), cash flow, party statement, party-wise profit and
item-wise by party (party = the supplier on the DC line), margin by item, CC, delivered vs accepted, vendor-wise
purchase, monthly summary, and expenses by type, person and fund. Each has a date range, Excel, Print and Share
(shares the Excel where the browser can, else saves it). **Daily Checklist** is the DAILY LOG CHECK sheet's 12 tasks,
ticked per day and shared by all workspaces; the month grid shows past days missed, and exports to Excel. Phase 6 only
adds a table, so the data in `data/` keeps working.

Offline (Phase 7): the app can be installed (Chrome or Edge: the install icon in the address bar, or **Install app**
at the top) and keeps itself and the data last seen on the device, so it opens and shows records with no internet.
A new or changed **DC, purchase bill or money entry** saved with no internet waits on the device: the button at the top
says how many are waiting, and they are sent, in order, as soon as the server can be reached. A new DC left without a
number gets the next number when it arrives. If someone changed the same record in the meantime, the button turns red
and shows both versions side by side to keep one. Everything else (deleting, invoices, reports) needs the internet.
Browsers allow offline use only on `localhost` or an `https://` address, so other devices on the office network get it
once the app is hosted with https. Phase 7 adds no tables.

Phase 8 (import and go-live, local part): **Utilities → Import from Excel** holds the rate sheet and monthly workbook
loads in one place; **Utilities → Backup** (owner only) downloads everything as one zip. Five wrong passwords lock that
username for 15 minutes. Under **Settings → Users** the owner edits a user: name, role, a new password, or switching
them off (both log that user out everywhere). An owner who forgot their own password, with the app stopped:

```powershell
cd E:\kunal\app\backend; .venv\Scripts\python -m app.auth <username>
```

It asks for the new password twice. On each start the app adds new tables and new columns by itself, so the data is never wiped
for an update. A new column must be nullable or have a server default; renaming a column or changing its type needs a
hand-written step (or Alembic) when it first comes up. Hosting on a server comes next.

To keep the database files somewhere else (a test folder, a server disk), set `APP_DATA_DIR` before starting the backend.

Updates of Dec 2026 (the client's list): each workspace has its **own items** (Canteen: dry and wet, Gat 1: ration,
Gat 2: vegetable); pickers offer only those, and a line with another workspace's item is refused. A name belongs to one
workspace only. A changed **tender rate** flags the item (red tag, filter, a count on the sidebar) until the owner
presses Mark checked. **Demand orders** remember each item's vendor (it becomes the item's default vendor), have an
Edit button, and carry dry/wet per line. **DCs** have Delivery To, a CC box per line (blank = delivered - accepted),
a Columns picker when printing, and on the list tick boxes to download (zip of PDFs), share (WhatsApp where the
browser can share files) or email many at once. **Home** shows sales vs purchases for 6 months and the month by jail
and type. **Purchase bills** have Purchased for (the jail); in Gat 2 the bill number fills in by itself. **Purchase
orders** have Supply to. All of these add only nullable columns, so the data keeps working.

## Supabase (optional)

The app runs on the files in `data/` unless `backend/.env` sets `DATABASE_URL`. To move to Supabase:

1. In Supabase, make a project (region: Mumbai, ap-south-1), then **Connect → Session pooler** and copy the URI.
2. Copy `backend/.env.example` to `backend/.env` and paste the URI there, with your database password in it. `.env`
   stays on this computer: never send it to anyone or put it on GitHub (`.gitignore` already leaves it out).
3. Stop the app, then copy the data across (the Supabase database must still be empty):

   ```powershell
   cd E:\kunal\app\backend; .venv\Scripts\python -m app.backup ..\data supabase
   ```

4. Start the app again: it now reads and writes Supabase. Delete `backend/.env` to go back to the files in `data/`
   (which keep the data as it was before the move).

Workspaces become the Postgres schemas `canteen`, `gat1` and `gat2`; shared tables stay in `public`. The driver is
pg8000 (pure Python), because Windows Application Control on this laptop blocks compiled drivers. Supabase's free plan
keeps no backups, so keep using **Utilities → Backup**.

## Online: Render + Supabase

`render.yaml` and `Dockerfile` put the app on Render (Docker, free plan, Singapore) with its data in Supabase.
In Render: **New → Blueprint**, pick the GitHub repo, and paste the Supabase Session pooler URI as `DATABASE_URL`.
Render makes a `SETUP_CODE`: the first visit asks for it to create the owner account. Each push to `main` runs
`.github/workflows/tests.yml` (tests on SQLite and Postgres, website build), and Render deploys it only when that
passes. The free plan sleeps after 15 idle minutes (the next visit takes about a minute) and blocks Gmail's SMTP,
so vendor emails need Render's Starter plan.

To give the live site the laptop's item list and dated prices (HSN, GST and units too; nothing else, and each item's
default vendor left blank), put the Supabase URI in `backend/.env` for a moment, then run the command below and
delete `.env`. It refuses if the live site already has items.

```powershell
cd E:\kunal\app\backend; .venv\Scripts\python -m app.backup ..\data supabase items
```

## Backup and restore

**Utilities → Backup** downloads a zip of SQLite files with every table (users and attached photos included), from
`data/` or from Supabase alike. To restore one: stop the app, unzip it into a new folder, then copy it into an empty
database, either Supabase (empty project) or an empty folder used as `data/`:

```powershell
cd E:\kunal\app\backend; .venv\Scripts\python -m app.backup C:\path\to\unzipped-backup supabase
```

```powershell
cd E:\kunal\app\backend; .venv\Scripts\python -m app.backup C:\path\to\unzipped-backup ..\data-restored
```

(then rename `data-restored` to `data` after moving the old `data` aside). The copy refuses a database that already has data.

## Tests and type-check

```powershell
cd E:\kunal\app\backend; .venv\Scripts\python -m pytest
```

To run the same tests on Postgres too, point `TEST_DATABASE_URL` at a throwaway database (never Supabase: each test
wipes it), e.g. one in Docker (`docker run -d -e POSTGRES_PASSWORD=pgtest -p 55432:5432 postgres:17`):

```powershell
cd E:\kunal\app\backend; $env:TEST_DATABASE_URL = "postgresql://postgres:pgtest@localhost:55432/postgres"; .venv\Scripts\python -m pytest
```

```powershell
cd E:\kunal\app\frontend; npm run build
```

