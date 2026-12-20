"""
Condominium Visitor Registration Form Auto-Filler & Scheduler
Target Form: VISITOR REGISTRATION FORM (Google Forms)

Requirements:
    pip install -r requirements.txt
    python -m playwright install msedge

Usage:
    python visitor_auto_submitter.py              # Launch GUI
    python visitor_auto_submitter.py --setup      # Open Edge to sign in to Google once
    python visitor_auto_submitter.py --dry-run    # Fill form & stop before Submit
    python visitor_auto_submitter.py --run-now    # Fill & submit if today matches schedule
    python visitor_auto_submitter.py --force      # Fill & submit immediately regardless of schedule
    python visitor_auto_submitter.py --test-notify # Send a test Windows notification pop-up
"""

import argparse
import datetime
import json
import re
import subprocess
import sys
import threading
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk

# Replace the placeholder below with your own Google Form hyperlink,
# e.g. "https://docs.google.com/forms/d/e/YOUR_FORM_ID/viewform"
FORM_URL = "INSERT_YOUR_GOOGLE_FORM_HYPERLINK_HERE"

APP_DIR = Path(__file__).resolve().parent
CONFIG_PATH = APP_DIR / "visitor_config.json"
PROFILE_DIR = APP_DIR / "edge_google_profile"
HISTORY_LOG_PATH = APP_DIR / "submission_history.log"

WEEKDAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

TEXT_FIELDS = [
    ("owner_name", "OWNER NAME"),
    ("unit_number", "UNIT NUMBER"),
    ("owner_hp", "OWNER H/P"),
    ("visitor_name", "VISITOR NAME"),
    ("purpose_of_visit", "PURPOSE OF VISIT"),
    ("visitor_vehicle", "VISITOR VEHICLE"),
]


def _default_config() -> dict:
    today = datetime.date.today()
    today_str = today.isoformat()
    return {
        "record_email": True,
        "owner_name": "",
        "unit_number": "",
        "owner_hp": "",
        "visitor_name": "",
        "purpose_of_visit": "",
        "visitor_vehicle": "",
        "time_of_visit_hrs": "10",
        "time_of_visit_min": "00",
        "time_of_visit_sec": "00",
        "time_out_option": "<5 HOUR",
        "time_out_other": "",
        "visit_date_mode": "today",  # "today", "tomorrow", "fixed"
        "fixed_start_date": today_str,
        "fixed_end_date": today_str,
        "schedule_mode": "everyday",  # "everyday", "weekdays", "specific_dates", "date_range"
        "submit_time": "08:00",
        "weekdays": ["Mon", "Tue", "Wed", "Thu", "Fri"],
        "specific_dates": "",
        "range_start": today_str,
        "range_end": (today + datetime.timedelta(days=7)).isoformat(),
        "headless": False,
    }


def write_history(status: str, detail: str) -> None:
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with HISTORY_LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(f"[{ts}] {status}: {detail}\n")


def _escape_toast_text(text: str) -> str:
    return (
        text.replace("\n", " ")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("'", "''")
    )


def send_windows_notification(title: str, message: str) -> None:
    """Show a native Windows 10/11 toast notification without extra packages."""
    if sys.platform != "win32":
        return

    safe_title = _escape_toast_text(title)
    safe_msg = _escape_toast_text(message[:220])

    ps_script = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null; "
        "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null; "
        "$template = '<toast><visual><binding template=\"ToastText02\">"
        f'<text id="1">{safe_title}</text>'
        f'<text id="2">{safe_msg}</text>'
        "</binding></visual></toast>'; "
        "$xml = New-Object Windows.Data.Xml.Dom.XmlDocument; "
        "$xml.LoadXml($template); "
        "$toast = [Windows.UI.Notifications.ToastNotification]::new($xml); "
        "$appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'; "
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show($toast);"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
            check=False,
            timeout=10,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass


def load_config() -> dict:
    defaults = _default_config()
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            return {**defaults, **data}
        except Exception:
            pass
    return defaults


def save_config(cfg: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def should_run_on_date(cfg: dict, target_date: datetime.date) -> bool:
    mode = cfg.get("schedule_mode", "everyday")
    if mode == "everyday":
        return True
    if mode == "weekdays":
        return WEEKDAY_NAMES[target_date.weekday()] in cfg.get("weekdays", [])
    if mode == "specific_dates":
        dates = {d.strip() for d in cfg.get("specific_dates", "").split(",") if d.strip()}
        return target_date.isoformat() in dates
    if mode == "date_range":
        try:
            start = datetime.date.fromisoformat(cfg.get("range_start", ""))
            end = datetime.date.fromisoformat(cfg.get("range_end", ""))
            return start <= target_date <= end
        except ValueError:
            return False
    return False


def resolve_visit_dates(cfg: dict, ref_date: datetime.date) -> tuple[str, str]:
    mode = cfg.get("visit_date_mode", "today")
    if mode == "today":
        d = ref_date.isoformat()
        return d, d
    if mode == "tomorrow":
        d = (ref_date + datetime.timedelta(days=1)).isoformat()
        return d, d
    fallback = ref_date.isoformat()
    return (
        cfg.get("fixed_start_date", fallback),
        cfg.get("fixed_end_date", fallback),
    )


def _validate_form_url() -> None:
    url = FORM_URL.strip()
    if not url or "INSERT_YOUR_GOOGLE_FORM_HYPERLINK_HERE" in url:
        raise ValueError(
            "FORM_URL is still set to the placeholder. "
            "Open visitor_auto_submitter.py and replace FORM_URL with your Google Form hyperlink."
        )


def _launch_edge_context(p, headless: bool = False):
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    return p.chromium.launch_persistent_context(
        user_data_dir=str(PROFILE_DIR),
        channel="msedge",
        headless=headless,
        chromium_sandbox=True,
        ignore_default_args=["--enable-automation"],
        args=["--disable-blink-features=AutomationControlled"],
    )


def _get_active_page(context):
    return context.pages[0] if context.pages else context.new_page()


def _wait_until_closed(page) -> None:
    try:
        page.wait_for_event("close", timeout=0)
    except Exception:
        pass


def setup_google_login(log=print) -> None:
    _validate_form_url()
    from playwright.sync_api import sync_playwright

    log("Opening Microsoft Edge for one-time Google Sign-In...")
    log("Please sign in to your Google account in the browser, then close the window.")

    with sync_playwright() as p, _launch_edge_context(p, headless=False) as context:
        page = _get_active_page(context)
        page.goto(FORM_URL, wait_until="domcontentloaded")
        _wait_until_closed(page)
    log("Browser closed. Google session saved.")


def _find_question(page, label: str):
    return page.locator('div[role="listitem"]').filter(
        has=page.locator('[role="heading"]', has_text=re.compile(rf"^\s*{re.escape(label)}", re.I))
    ).first


def _fill_text(page, label: str, value: str) -> None:
    item = _find_question(page, label)
    field = item.locator("input[type='text'], textarea").first
    field.wait_for(state="visible", timeout=10000)
    field.fill(value)


def _fill_date(page, label: str, yyyy_mm_dd: str) -> None:
    item = _find_question(page, label)
    field = item.locator("input[type='date']").first
    field.wait_for(state="visible", timeout=10000)
    field.fill(yyyy_mm_dd)
    field.dispatch_event("change")
    field.blur()


def _fill_duration(page, label: str, hrs: str, mins: str, secs: str) -> None:
    item = _find_question(page, label)
    inputs = item.locator("input[type='text'], input[type='number']")
    count = inputs.count()
    if count < 2:
        raise RuntimeError(f"Unexpected input count ({count}) for duration field '{label}'")

    parts = (hrs, mins, secs)[: 3 if count >= 3 else 2]
    for idx, val in enumerate(parts):
        inputs.nth(idx).fill(val.strip().zfill(2))
    inputs.nth(len(parts) - 1).blur()


def _select_radio(page, label: str, option_text: str, other_text: str = "") -> None:
    item = _find_question(page, label)
    if option_text == "Other":
        item.locator('div[role="radio"]').last.click()
        if other_text:
            item.locator("input[type='text']").last.fill(other_text)
        return

    pattern = re.compile(rf"^\s*{re.escape(option_text)}\s*$", re.I)
    radio = item.get_by_role("radio", name=pattern).first
    if radio.count() == 0:
        radio = item.locator(f'div[role="radio"][data-value="{option_text}"]').first
    if radio.count() == 0:
        radio = item.locator("label").filter(has_text=pattern).first
    radio.click()


def _collect_validation_errors(page) -> list[str]:
    errors = []
    items = page.locator('div[role="listitem"]')
    for i in range(items.count()):
        item = items.nth(i)
        alert = item.locator('[role="alert"]')
        if alert.count() > 0 and alert.first.is_visible():
            heading = item.locator('[role="heading"]').first.inner_text().replace("\n", " ")
            err_txt = alert.first.inner_text().replace("\n", " ")
            errors.append(f"{heading}: {err_txt}")
    return errors


def submit_form(cfg: dict, dry_run: bool = False, log=print) -> bool:
    _validate_form_url()
    missing = [label for key, label in TEXT_FIELDS if not str(cfg.get(key, "")).strip()]
    if missing:
        raise ValueError(f"Missing required config fields: {', '.join(missing)}")

    from playwright.sync_api import sync_playwright

    start_date, end_date = resolve_visit_dates(cfg, datetime.date.today())
    log(f"Launching Edge ({'dry-run' if dry_run else 'live submit'})...")

    try:
        with sync_playwright() as p, _launch_edge_context(
            p, headless=bool(cfg.get("headless", False)) and not dry_run
        ) as context:
            page = _get_active_page(context)
            page.goto(FORM_URL, wait_until="networkidle")

            if page.get_by_text("Sign in to continue", exact=False).is_visible():
                raise RuntimeError(
                    "Google Sign-In required. Run '1. Sign In to Google' (--setup) first."
                )

            if cfg.get("record_email", True):
                email_cb = page.locator('div[role="checkbox"]').first
                if email_cb.is_visible() and email_cb.get_attribute("aria-checked") != "true":
                    email_cb.click()

            log("Filling Page 1 fields...")
            for key, label in TEXT_FIELDS:
                _fill_text(page, label, cfg[key])
            _fill_date(page, "START OF DATE VISIT", start_date)
            _fill_date(page, "END OF DATE VISIT", end_date)
            _fill_duration(
                page,
                "TIME OF VISIT",
                str(cfg.get("time_of_visit_hrs", "10")),
                str(cfg.get("time_of_visit_min", "00")),
                str(cfg.get("time_of_visit_sec", "00")),
            )
            _select_radio(
                page,
                "TIME OUT",
                cfg.get("time_out_option", "<5 HOUR"),
                cfg.get("time_out_other", ""),
            )

            next_btn = page.get_by_role("button", name=re.compile(r"^Next$", re.I))
            if next_btn.is_visible():
                log("Clicking Next...")
                next_btn.click()

            if dry_run:
                log("DRY RUN: Stopped before Submit. Inspect the browser window, then close it.")
                _wait_until_closed(page)
                write_history("DRY_RUN", f"Filled form for visit date {start_date} to {end_date}.")
                return True

            submit_btn = page.get_by_role("button", name=re.compile(r"^Submit$", re.I))
            try:
                submit_btn.wait_for(state="visible", timeout=10000)
            except Exception:
                val_errors = _collect_validation_errors(page)
                headings = page.locator('[role="heading"]').all_inner_texts()
                if val_errors:
                    raise RuntimeError(
                        "Form stayed on Page 1 due to validation errors:\n- "
                        + "\n- ".join(val_errors)
                    )
                raise RuntimeError(
                    f"Submit button not found after Next. Page headings: {headings}"
                )

            log("Submitting form...")
            submit_btn.click()
            page.get_by_text("Your response has been recorded", exact=False).wait_for(
                timeout=15000
            )
            msg = f"Submitted for visit date {start_date} to {end_date}."
            log(f"SUCCESS: {msg}")
            write_history("SUCCESS", msg)
            send_windows_notification("Condo Visitor Form Sent", msg)
            return True
    except Exception as exc:
        if not dry_run:
            err_msg = str(exc).replace("\n", " | ")
            write_history("ERROR", err_msg)
            send_windows_notification("Condo Visitor Form FAILED", err_msg)
        raise


class VisitorApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("Condo Visitor Registration Auto-Submitter")
        self.root.geometry("680x760")
        self.cfg = load_config()
        self.scheduler_running = False
        self._stop_event = threading.Event()
        self.last_submitted_date = None
        self._build_ui()

    def _build_ui(self):
        nb = ttk.Notebook(self.root)
        nb.pack(fill="both", expand=True, padx=10, pady=8)

        form_tab = ttk.Frame(nb, padding=10)
        sched_tab = ttk.Frame(nb, padding=10)
        nb.add(form_tab, text="Form Details")
        nb.add(sched_tab, text="Schedule & Date Selection")

        # --- Form Details Tab ---
        self.vars = {}
        for idx, (key, label) in enumerate(TEXT_FIELDS):
            ttk.Label(form_tab, text=f"{label} *").grid(row=idx, column=0, sticky="w", pady=4)
            var = tk.StringVar(value=self.cfg.get(key, ""))
            self.vars[key] = var
            ttk.Entry(form_tab, textvariable=var, width=42).grid(
                row=idx, column=1, sticky="ew", pady=4
            )

        row = len(TEXT_FIELDS)
        ttk.Label(form_tab, text="TIME OF VISIT (Hrs : Min : Sec) *").grid(
            row=row, column=0, sticky="w", pady=4
        )
        t_frame = ttk.Frame(form_tab)
        t_frame.grid(row=row, column=1, sticky="w", pady=4)
        for subkey, default in [
            ("time_of_visit_hrs", "10"),
            ("time_of_visit_min", "00"),
            ("time_of_visit_sec", "00"),
        ]:
            v = tk.StringVar(value=self.cfg.get(subkey, default))
            self.vars[subkey] = v
            ttk.Entry(t_frame, textvariable=v, width=5).pack(side="left", padx=2)

        row += 1
        ttk.Label(form_tab, text="TIME OUT *").grid(row=row, column=0, sticky="w", pady=4)
        to_frame = ttk.Frame(form_tab)
        to_frame.grid(row=row, column=1, sticky="w", pady=4)
        self.vars["time_out_option"] = tk.StringVar(
            value=self.cfg.get("time_out_option", "<5 HOUR")
        )
        for opt in ["<5 HOUR", "STAY OVERNIGHT", "Other"]:
            ttk.Radiobutton(
                to_frame, text=opt, value=opt, variable=self.vars["time_out_option"]
            ).pack(side="left", padx=4)
        self.vars["time_out_other"] = tk.StringVar(
            value=self.cfg.get("time_out_other", "")
        )
        ttk.Entry(to_frame, textvariable=self.vars["time_out_other"], width=14).pack(
            side="left", padx=4
        )

        row += 1
        ttk.Label(form_tab, text="VISIT DATE MODE *").grid(
            row=row, column=0, sticky="w", pady=4
        )
        vd_frame = ttk.Frame(form_tab)
        vd_frame.grid(row=row, column=1, sticky="w", pady=4)
        self.vars["visit_date_mode"] = tk.StringVar(
            value=self.cfg.get("visit_date_mode", "today")
        )
        for val, lbl in [
            ("today", "Auto (Today)"),
            ("tomorrow", "Auto (Tomorrow)"),
            ("fixed", "Fixed Dates"),
        ]:
            ttk.Radiobutton(
                vd_frame, text=lbl, value=val, variable=self.vars["visit_date_mode"]
            ).pack(side="left", padx=4)

        row += 1
        ttk.Label(form_tab, text="Fixed Start / End (YYYY-MM-DD)").grid(
            row=row, column=0, sticky="w", pady=4
        )
        fd_frame = ttk.Frame(form_tab)
        fd_frame.grid(row=row, column=1, sticky="w", pady=4)
        self.vars["fixed_start_date"] = tk.StringVar(
            value=self.cfg.get("fixed_start_date", "")
        )
        self.vars["fixed_end_date"] = tk.StringVar(
            value=self.cfg.get("fixed_end_date", "")
        )
        ttk.Entry(fd_frame, textvariable=self.vars["fixed_start_date"], width=13).pack(
            side="left", padx=2
        )
        ttk.Label(fd_frame, text="to").pack(side="left", padx=4)
        ttk.Entry(fd_frame, textvariable=self.vars["fixed_end_date"], width=13).pack(
            side="left", padx=2
        )

        row += 1
        self.vars["record_email"] = tk.BooleanVar(
            value=self.cfg.get("record_email", True)
        )
        ttk.Checkbutton(
            form_tab,
            text="Check 'Record my email address with my response'",
            variable=self.vars["record_email"],
        ).grid(row=row, column=1, sticky="w", pady=6)

        form_tab.columnconfigure(1, weight=1)

        # --- Schedule Tab ---
        self.vars["schedule_mode"] = tk.StringVar(
            value=self.cfg.get("schedule_mode", "everyday")
        )
        ttk.Label(sched_tab, text="Submission Frequency:", font=("Segoe UI", 10, "bold")).pack(
            anchor="w", pady=(0, 6)
        )

        for val, lbl in [
            ("everyday", "Every day"),
            ("weekdays", "Selected days of the week"),
            ("specific_dates", "Specific dates (comma-separated YYYY-MM-DD)"),
            ("date_range", "Date range (every day from Start to End)"),
        ]:
            ttk.Radiobutton(
                sched_tab, text=lbl, value=val, variable=self.vars["schedule_mode"]
            ).pack(anchor="w", pady=2)

        wd_frame = ttk.LabelFrame(sched_tab, text="Weekdays", padding=8)
        wd_frame.pack(fill="x", pady=8)
        self.weekday_vars = {}
        saved_days = set(self.cfg.get("weekdays", []))
        for day in WEEKDAY_NAMES:
            v = tk.BooleanVar(value=day in saved_days)
            self.weekday_vars[day] = v
            ttk.Checkbutton(wd_frame, text=day, variable=v).pack(side="left", padx=6)

        sd_frame = ttk.LabelFrame(sched_tab, text="Specific Dates (YYYY-MM-DD, ...)", padding=8)
        sd_frame.pack(fill="x", pady=6)
        self.vars["specific_dates"] = tk.StringVar(
            value=self.cfg.get("specific_dates", "")
        )
        ttk.Entry(sd_frame, textvariable=self.vars["specific_dates"]).pack(fill="x")

        dr_frame = ttk.LabelFrame(sched_tab, text="Date Range (YYYY-MM-DD)", padding=8)
        dr_frame.pack(fill="x", pady=6)
        self.vars["range_start"] = tk.StringVar(value=self.cfg.get("range_start", ""))
        self.vars["range_end"] = tk.StringVar(value=self.cfg.get("range_end", ""))
        ttk.Entry(dr_frame, textvariable=self.vars["range_start"], width=14).pack(
            side="left", padx=4
        )
        ttk.Label(dr_frame, text="to").pack(side="left", padx=4)
        ttk.Entry(dr_frame, textvariable=self.vars["range_end"], width=14).pack(
            side="left", padx=4
        )

        time_frame = ttk.Frame(sched_tab)
        time_frame.pack(fill="x", pady=8)
        ttk.Label(time_frame, text="Auto-submit time (24h HH:MM):").pack(side="left")
        self.vars["submit_time"] = tk.StringVar(
            value=self.cfg.get("submit_time", "08:00")
        )
        ttk.Entry(time_frame, textvariable=self.vars["submit_time"], width=8).pack(
            side="left", padx=8
        )
        self.vars["headless"] = tk.BooleanVar(value=self.cfg.get("headless", False))
        ttk.Checkbutton(
            time_frame, text="Run browser in background (headless)", variable=self.vars["headless"]
        ).pack(side="left", padx=12)

        # --- Action Buttons ---
        btn_frame = ttk.Frame(self.root, padding=(10, 4))
        btn_frame.pack(fill="x")
        ttk.Button(btn_frame, text="Save Settings", command=self.on_save).pack(
            side="left", padx=4
        )
        ttk.Button(btn_frame, text="1. Sign In to Google", command=self.on_setup).pack(
            side="left", padx=4
        )
        ttk.Button(
            btn_frame, text="2. Test Fill (Dry Run)", command=lambda: self._run_submit(True)
        ).pack(side="left", padx=4)
        ttk.Button(
            btn_frame, text="3. Submit Now", command=lambda: self._run_submit(False)
        ).pack(side="left", padx=4)
        self.sched_btn = ttk.Button(
            btn_frame, text="Start Auto-Scheduler", command=self.toggle_scheduler
        )
        self.sched_btn.pack(side="right", padx=4)

        # --- Log Output ---
        self.log_box = scrolledtext.ScrolledText(self.root, height=11, state="disabled")
        self.log_box.pack(fill="both", padx=10, pady=(4, 10))
        self.log("Ready. First-time users: click '1. Sign In to Google' once.")

    def log(self, msg: str):
        ts = datetime.datetime.now().strftime("%H:%M:%S")

        def _append():
            self.log_box.configure(state="normal")
            self.log_box.insert("end", f"[{ts}] {msg}\n")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")

        self.root.after(0, _append)

    def _collect_config(self) -> dict:
        cfg = {k: v.get() for k, v in self.vars.items()}
        cfg["weekdays"] = [d for d, v in self.weekday_vars.items() if v.get()]
        return cfg

    def on_save(self):
        self.cfg = self._collect_config()
        save_config(self.cfg)
        self.log(f"Settings saved to {CONFIG_PATH.name}.")

    def _run_bg(self, fn):
        threading.Thread(target=fn, daemon=True).start()

    def on_setup(self):
        self._run_bg(lambda: self._safe_call(lambda: setup_google_login(self.log)))

    def _run_submit(self, dry_run: bool):
        self.on_save()
        cfg_snapshot = dict(self.cfg)
        self._run_bg(
            lambda: self._safe_call(lambda: submit_form(cfg_snapshot, dry_run=dry_run, log=self.log))
        )

    def _safe_call(self, fn):
        try:
            fn()
        except Exception as exc:
            err_msg = str(exc)
            self.log(f"ERROR: {err_msg}")
            self.root.after(0, lambda msg=err_msg: messagebox.showerror("Error", msg))

    def toggle_scheduler(self):
        if self.scheduler_running:
            self.scheduler_running = False
            self._stop_event.set()
            self.sched_btn.configure(text="Start Auto-Scheduler")
            self.log("Auto-scheduler stopped.")
        else:
            self.on_save()
            self.scheduler_running = True
            self._stop_event = threading.Event()
            stop_event = self._stop_event
            self.sched_btn.configure(text="Stop Auto-Scheduler")
            self.log(
                f"Auto-scheduler started (mode={self.cfg['schedule_mode']}, time={self.cfg['submit_time']})."
            )
            self._run_bg(lambda: self._scheduler_loop(stop_event))

    def _scheduler_loop(self, stop_event: threading.Event):
        while not stop_event.is_set():
            now = datetime.datetime.now()
            today = now.date()
            target_hhmm = self.cfg.get("submit_time", "08:00").strip()
            current_hhmm = now.strftime("%H:%M")

            if (
                self.last_submitted_date != today
                and current_hhmm == target_hhmm
                and should_run_on_date(self.cfg, today)
            ):
                self.last_submitted_date = today
                cfg_snapshot = dict(self.cfg)
                self.log(f"Scheduled trigger matched ({today} {current_hhmm}). Running...")
                self._safe_call(lambda: submit_form(cfg_snapshot, dry_run=False, log=self.log))
            stop_event.wait(20)


def main():
    parser = argparse.ArgumentParser(description="Condo Visitor Form Auto-Submitter")
    parser.add_argument("--setup", action="store_true", help="Sign in to Google once")
    parser.add_argument("--dry-run", action="store_true", help="Fill form without submitting")
    parser.add_argument("--run-now", action="store_true", help="Submit immediately if scheduled today")
    parser.add_argument("--force", action="store_true", help="Submit immediately regardless of schedule")
    parser.add_argument("--test-notify", action="store_true", help="Send a test Windows notification pop-up")
    args = parser.parse_args()

    if args.test_notify:
        send_windows_notification(
            "Condo Visitor Form Alert Test",
            "Windows notifications are working.",
        )
        print("Test notification sent.")
    elif args.setup:
        setup_google_login()
    elif args.dry_run:
        submit_form(load_config(), dry_run=True)
    elif args.force:
        submit_form(load_config(), dry_run=False)
    elif args.run_now:
        cfg = load_config()
        if should_run_on_date(cfg, datetime.date.today()):
            submit_form(cfg, dry_run=False)
        else:
            write_history("SKIPPED", "Today is not in the configured schedule.")
            print("Today is not in the configured schedule. Skipping.")
    else:
        root = tk.Tk()
        VisitorApp(root)
        root.mainloop()


if __name__ == "__main__":
    main()
