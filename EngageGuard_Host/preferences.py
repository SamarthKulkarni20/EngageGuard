"""Native settings keep project credentials out of the Streamlit browser."""
import re
import tkinter as tk
from tkinter import messagebox, ttk

from . import host_support as store


def validate(profile):
    store.validate_settings(profile["url"], profile["key"], profile["secret"],
                            profile["base"], 2, 60, 15)
    if not re.fullmatch(r"wss://[a-zA-Z0-9-]+\.livekit\.cloud/?", profile["url"]):
        raise ValueError("Check the project URL.")
    base = profile["base"]
    if base != store.LOCAL_BASE and not re.fullmatch(
            r"https://[a-zA-Z0-9.-]+(?::[0-9]{1,5})?/", base):
        raise ValueError("Use a dedicated HTTPS origin without a path.")
    if store.urlsplit(base).port == 0:
        raise ValueError("Invalid port.")


def profile_status():
    try:
        profile = store.load_profile()
        if not profile:
            return "missing", None
        validate(profile)
        return "saved", profile["base"]
    except Exception:
        return "invalid", None


def main():
    root = tk.Tk()
    root.title("EngageGuard · Meeting settings")
    root.configure(bg="#f5f7fc")
    root.resizable(False, False)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background="#f5f7fc", foreground="#182544", font=("Segoe UI", 10))
    style.configure("TEntry", padding=7, fieldbackground="white")
    style.configure("TButton", padding=8)
    style.configure("Save.TButton", background="#5045ce", foreground="white")
    style.map("Save.TButton", background=[("active", "#362ca3")])
    panel = ttk.Frame(root, padding=26)
    panel.pack()

    def note(text, **kw):
        ttk.Label(panel, text=text, wraplength=450, **kw).pack(anchor="w", pady=(8, 4))

    note("LiveKit settings", font=("Segoe UI", 18, "bold"))
    note("Saved with Windows encryption for this account. Your project key and secret stay on this computer.")
    try:
        current = store.load_profile() or {}
    except Exception:
        current = {}
        note("The saved profile could not be read. Enter the details again.")
    if current:
        note("Leave API key and secret blank to keep the saved values.")
    fields = {}
    for name, label in (("url","LiveKit project URL  (wss://…)"), ("key","API key"),
                        ("secret","API secret"), ("base","Custom guest address  ·  optional")):
        note(label)
        field = ttk.Entry(panel, width=58, show="•" if name in ("key","secret") else "")
        field.pack(fill="x")
        if name in ("url", "base") and name in current and current[name] != store.LOCAL_BASE:
            field.insert(0, current[name])
        fields[name] = field
    note("Leave blank for automatic guest access. Set a custom HTTPS proxy only if you manage your own guest service.")
    actions = ttk.Frame(panel)
    actions.pack(fill="x", pady=(20, 0))

    def save():
        p = {k: field.get().strip() for k, field in fields.items()}
        for k in ("key", "secret"):
            if not p[k]:
                p[k] = current.get(k, "")
        p["base"] = p["base"].rstrip("/") + "/" if p["base"] else store.LOCAL_BASE
        try:
            validate(p)
            store.save_profile(p)
        except Exception:
            messagebox.showerror("Could not save", "Check the LiveKit Cloud URL, key and secret. Use only a trusted HTTPS origin for remote guests. Windows encryption must be available.", parent=root)
            return
        root.destroy()

    def forget():
        if messagebox.askyesno("Forget settings?", "Remove this account’s saved meeting credentials?", parent=root):
            try:
                store.forget_profile()
            except OSError:
                messagebox.showerror("Could not remove profile", "Check Windows file permissions.", parent=root)
                return
            root.destroy()

    ttk.Button(actions, text="Forget profile", command=forget).pack(side="left")
    ttk.Button(actions, text="Save settings", style="Save.TButton", command=save).pack(side="right")
    ttk.Button(actions, text="Cancel", command=root.destroy).pack(side="right", padx=8)
    root.update_idletasks()
    root.geometry(f"+{max(0,(root.winfo_screenwidth()-root.winfo_width())//2)}+{max(0,(root.winfo_screenheight()-root.winfo_height())//2)}")
    root.lift()
    root.attributes("-topmost", True)
    root.after(500, lambda: root.attributes("-topmost", False))
    root.mainloop()


if __name__ == "__main__":
    main()
