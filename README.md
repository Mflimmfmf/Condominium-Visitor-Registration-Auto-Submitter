# Condo Visitor Registration Auto-Submitter

A lightweight desktop GUI & CLI automation tool built with Python and Playwright to automatically fill out and submit a **Condominium Visitor Registration Google Form** on a flexible schedule—with one-time Google Sign-In persistence, dry-run testing, submission history logging, and native Windows toast notifications.

---

## Features

- **User-Friendly Desktop GUI (Tkinter)** — Configure owner/visitor details, visit dates, and submission schedules without touching code.
- **One-Time Google Sign-In** — Uses a local persistent Microsoft Edge profile so you only need to sign in to Google once.
- **Flexible Scheduling** — Run every day, on selected weekdays, on specific dates, or across a date range at your chosen 24-hour time.
- **Dynamic Visit Dates** — Automatically fills **Today**, **Tomorrow**, or **Fixed Start/End Dates**.
- **Safe Dry-Run Mode** — Fills the entire form and pauses right before clicking **Submit** so you can verify everything visually.
- **CLI Support** — Run headless or integrate with Windows Task Scheduler via command-line flags.
- **Windows Toast Notifications & History Log** — Get instant desktop alerts and a local `submission_history.log` for every run.

---

## Prerequisites

- **OS:** Windows 10 / 11 *(toast notifications use native Windows Runtime; form automation works anywhere Python + Edge + Playwright are available)*
- **Python:** Python 3.10 or newer (with `tkinter`, included by default in standard Windows Python installers)
- **Browser:** Microsoft Edge

---

## Quick Start

### 1. Clone the repository

```bash
git clone https://github.com/<your-username>/<your-repo-name>.git
cd <your-repo-name>
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
python -m playwright install msedge
```

### 3. Insert Your Own Google Form Hyperlink (Required)

Open `visitor_auto_submitter.py` and replace the placeholder in `FORM_URL` (near the top of the file) with your condominium's Google Form URL:

```python
# Replace the placeholder below with your own Google Form hyperlink,
# e.g. "https://docs.google.com/forms/d/e/YOUR_FORM_ID/viewform"
FORM_URL = "INSERT_YOUR_GOOGLE_FORM_HYPERLINK_HERE"
```

> **Note:** If your condominium's Google Form uses different question titles, update the labels in `TEXT_FIELDS` and the `_fill_date` / `_fill_duration` / `_select_radio` calls inside `submit_form()` to match your form's headings.

### 4. Launch the App

```bash
python visitor_auto_submitter.py
```

---

## First-Time Setup & Usage

### Using the GUI

1. **Enter Form Details:** Fill in `OWNER NAME`, `UNIT NUMBER`, `OWNER H/P`, `VISITOR NAME`, `PURPOSE OF VISIT`, `VISITOR VEHICLE`, `TIME OF VISIT`, `TIME OUT`, and your preferred `VISIT DATE MODE`.
2. **Configure Schedule (Optional):** Open the **Schedule & Date Selection** tab to choose submission frequency, submission time (`HH:MM`), and whether to run the browser in the background (`headless`).
3. **Click `Save Settings`:** Saves your preferences locally to `visitor_config.json`.
4. **Click `1. Sign In to Google`:** Opens Microsoft Edge to your Google Form. Sign in to your Google account once, then close the browser window to save the session.
5. **Click `2. Test Fill (Dry Run)`:** Verifies that all fields fill properly and pauses before submitting.
6. **Click `3. Submit Now`** to submit immediately, or **`Start Auto-Scheduler`** to keep the app running and submit automatically on schedule.

### Using the Command Line (CLI)

| Command | Description |
| :--- | :--- |
| `python visitor_auto_submitter.py` | Launch the desktop GUI |
| `python visitor_auto_submitter.py --setup` | Open Edge for one-time Google Sign-In |
| `python visitor_auto_submitter.py --dry-run` | Fill the form and stop before submitting |
| `python visitor_auto_submitter.py --run-now` | Submit immediately **only if** today matches your saved schedule |
| `python visitor_auto_submitter.py --force` | Submit immediately regardless of schedule |
| `python visitor_auto_submitter.py --test-notify` | Send a test Windows notification pop-up |

> **Tip (Windows Task Scheduler):** You can schedule `python visitor_auto_submitter.py --run-now` in Windows Task Scheduler instead of keeping the GUI open.

---

## Expected Google Form Fields

Out of the box, the script matches the following Google Form question headings (case-insensitive prefix match):

- **Text fields:** `OWNER NAME`, `UNIT NUMBER`, `OWNER H/P`, `VISITOR NAME`, `PURPOSE OF VISIT`, `VISITOR VEHICLE`
- **Date fields:** `START OF DATE VISIT`, `END OF DATE VISIT`
- **Duration / Time field:** `TIME OF VISIT`
- **Radio options:** `TIME OUT` (`<5 HOUR`, `STAY OVERNIGHT`, or `Other`)
- **Optional checkbox:** Record email address with response

---

## Privacy & Generated Files

At runtime, the application creates the following local files/folders in the project directory—all of which are excluded in `.gitignore` so your personal information is never accidentally committed:

- `visitor_config.json` — Your saved personal and visitor form settings
- `edge_google_profile/` — Local Microsoft Edge browser profile storing your Google session
- `submission_history.log` — Timestamped log of dry runs, submissions, skips, and errors

---

## Troubleshooting

- **`FORM_URL is still set to the placeholder`**: Open `visitor_auto_submitter.py` and paste your actual Google Form hyperlink into `FORM_URL`.
- **`Google Sign-In required`**: Click **1. Sign In to Google** (or run `--setup`), complete sign-in in Edge, and close the browser window.
- **`Form stayed on Page 1 due to validation errors`**: Check the error log—one of the form fields may have changed its label or failed Google Form validation (e.g. phone number format or required field).
- **Playwright / Edge fails to launch**: Re-run `python -m playwright install msedge` and make sure no other window is locking the `edge_google_profile/` folder.
