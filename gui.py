#!/usr/bin/env python3
"""Newsletter-style briefing. Read stories, click through, refresh when you want more."""

from __future__ import annotations

import json
import os
import queue
import re
import subprocess
import sys
import threading
import tomllib
import urllib.parse
import webbrowser
from pathlib import Path
from tkinter import Canvas, Frame, Label, TclError, Tk, ttk
from tkinter import font as tkfont

ROOT = Path(__file__).resolve().parent
RADAR = ROOT / "radar.py"
INBOX = ROOT / "inbox"

PAPER = "#f4f0e6"
INK = "#1c1917"
MUTED = "#57534e"
RULE = "#e7e0d4"
CARD = "#fffcf7"
ACCENT = "#1d4ed8"

TOPIC_COLOR = {
    "scientific-ai": "#5b4b8a",
    "security": "#b42318",
    "cloud": "#1d4ed8",
    "networking": "#047857",
    "hardware-re": "#c2410c",
    "ee-semiconductors": "#0f766e",
    "control-robotics": "#6d28d9",
    "photonics": "#0369a1",
    "materials-mechanical": "#92400e",
}

TOPIC_LABEL = {
    "scientific-ai": "Scientific AI",
    "security": "Security",
    "cloud": "Cloud",
    "networking": "Networking",
    "hardware-re": "Hardware",
    "ee-semiconductors": "Electrical / chips",
    "control-robotics": "Control & robotics",
    "photonics": "Photonics",
    "materials-mechanical": "Materials",
}


def load_topics() -> list[tuple[str, str]]:
    path = ROOT / "config.toml"
    topics: list[tuple[str, str]] = []
    if path.exists():
        with path.open("rb") as fh:
            cfg = tomllib.load(fh)
        for track in cfg.get("tracks", []):
            tid = track.get("id")
            if not tid:
                continue
            title = track.get("title") or TOPIC_LABEL.get(tid, tid)
            topics.append((tid, title))
    if not topics:
        topics = [(k, v) for k, v in TOPIC_LABEL.items()]
    return topics


def latest_briefing() -> Path | None:
    jsons = sorted(INBOX.glob("*.json"), reverse=True)
    if jsons:
        return jsons[0]
    mds = sorted(p for p in INBOX.glob("*.md") if p.name != ".gitkeep")
    return mds[-1] if mds else None


def parse_markdown_inbox(text: str) -> list[dict]:
    items: list[dict] = []
    track = ""
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("### "):
            track = line[4:].strip()
            i += 1
            continue
        if line.startswith("- **"):
            title = line.strip()[4:]
            if title.endswith("**"):
                title = title[:-2]
            title = title.strip().rstrip("*").strip()
            i += 1
            source, published, score = "", "", 0
            if i < len(lines) and "score" in lines[i]:
                meta = lines[i].strip()
                m = re.search(r"score\s+(\d+)\s+·\s+(.+)", meta)
                if m:
                    score = int(m.group(1))
                    rest = m.group(2)
                    if " — " in rest:
                        source, published = rest.split(" — ", 1)
                    else:
                        source = rest
                i += 1
            url = ""
            if i < len(lines) and "http" in lines[i]:
                url = lines[i].strip()
                i += 1
            summary = ""
            if i < len(lines) and lines[i].strip() and not lines[i].startswith("- **") and not lines[i].startswith("#"):
                summary = lines[i].strip()
                i += 1
            items.append(
                {
                    "title": title,
                    "url": url,
                    "source": source.strip(),
                    "track": track,
                    "published": published.strip(),
                    "summary": summary,
                    "score": score,
                }
            )
            continue
        i += 1
    return items


def load_stories(path: Path) -> tuple[str, list[dict]]:
    if path.suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        return str(data.get("date") or path.stem), list(data.get("items") or [])
    date = path.stem.split("-")[0:3]
    date_s = "-".join(date) if len(date) >= 3 else path.stem
    return date_s, parse_markdown_inbox(path.read_text(encoding="utf-8"))


def pretty_date(raw: str) -> str:
    raw = (raw or "").strip()
    if not raw:
        return ""
    m = re.search(r"(\d{4}-\d{2}-\d{2})", raw)
    if m:
        y, mo, d = m.group(1).split("-")
        months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
        return f"{months[int(mo) - 1]} {int(d)}"
    m = re.search(r"(\d{1,2}) (\w{3}) (\d{4})", raw)
    if m:
        return f"{m.group(2)} {m.group(1)}"
    if re.fullmatch(r"\d{4}", raw):
        return raw
    return raw[:16]


def scholar_url(title: str) -> str:
    return "https://scholar.google.com/scholar?" + urllib.parse.urlencode({"q": title})


def related_url(title: str) -> str:
    return "https://www.semanticscholar.org/search?" + urllib.parse.urlencode({"q": title})


class Newsletter:
    def __init__(self, root: Tk) -> None:
        self.root = root
        self.root.title("Radar")
        self.root.minsize(880, 640)
        self.root.geometry("1080x860")
        self.root.configure(bg=PAPER)
        self.topics = load_topics()
        self.topic = "all"
        self.show_more = False
        self.stories: list[dict] = []
        self.issue_date = ""
        self.busy = False
        self.proc: subprocess.Popen[str] | None = None
        self.out_q: queue.Queue = queue.Queue()
        self.cards: list[Frame] = []
        self._wheel = "stories"

        self.title_font = tkfont.Font(family="Georgia", size=28, weight="bold")
        self.kicker_font = tkfont.Font(family="Segoe UI", size=10)
        self.story_font = tkfont.Font(family="Georgia", size=14, weight="bold")
        self.body_font = tkfont.Font(family="Segoe UI", size=11)
        self.meta_font = tkfont.Font(family="Segoe UI", size=9)
        self.link_font = tkfont.Font(family="Segoe UI", size=10, underline=True)

        self._build()
        self._poll()
        self.load_latest()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    def _build(self) -> None:
        header = Frame(self.root, bg=PAPER, padx=36, pady=22)
        header.pack(fill="x")
        Label(header, text="Radar", font=self.title_font, bg=PAPER, fg=INK).pack(anchor="w")
        self.deck = Label(
            header,
            text="Today’s briefing",
            font=self.body_font,
            bg=PAPER,
            fg=MUTED,
            wraplength=900,
            justify="left",
        )
        self.deck.pack(anchor="w", pady=(6, 0))

        tools = Frame(header, bg=PAPER)
        tools.pack(anchor="w", pady=(14, 0))
        self.refresh_btn = ttk.Button(tools, text="Refresh briefing", command=self.refresh)
        self.refresh_btn.pack(side="left")
        self.status = Label(tools, text="", font=self.meta_font, bg=PAPER, fg=MUTED)
        self.status.pack(side="left", padx=12)

        chips = Frame(self.root, bg=PAPER, padx=28)
        chips.pack(fill="x", pady=(0, 8))
        self.chip_left = Label(
            chips, text="‹", font=self.story_font, bg=PAPER, fg=INK, cursor="hand2", padx=8
        )
        self.chip_left.pack(side="left", fill="y")
        self.chip_left.bind("<Button-1>", lambda _e: self._nudge_chips(-4))
        self.chip_right = Label(
            chips, text="›", font=self.story_font, bg=PAPER, fg=INK, cursor="hand2", padx=8
        )
        self.chip_right.pack(side="right", fill="y")
        self.chip_right.bind("<Button-1>", lambda _e: self._nudge_chips(4))
        self.chip_canvas = Canvas(chips, bg=PAPER, highlightthickness=0, bd=0, height=48)
        self.chip_canvas.pack(side="left", fill="x", expand=True)
        self.chip_bar = Frame(self.chip_canvas, bg=PAPER)
        self.chip_win = self.chip_canvas.create_window((0, 0), window=self.chip_bar, anchor="nw")
        self.chip_bar.bind("<Configure>", self._sync_chip_scroll)
        self.chip_canvas.bind("<Enter>", lambda _e: self._set_wheel("chips"))
        self.chip_canvas.bind("<Leave>", lambda _e: self._set_wheel("stories"))
        self._draw_chips()

        rule = Frame(self.root, bg=RULE, height=1)
        rule.pack(fill="x", padx=36, pady=(4, 0))

        wrap = Frame(self.root, bg=PAPER)
        wrap.pack(fill="both", expand=True, padx=24, pady=8)
        self.canvas = Canvas(wrap, bg=PAPER, highlightthickness=0, bd=0)
        scroll = ttk.Scrollbar(wrap, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = Frame(self.canvas, bg=PAPER)
        self.window_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", self._on_canvas_width)
        self.canvas.bind("<Enter>", lambda _e: self._set_wheel("stories"))
        self._wheel = "stories"
        self.root.bind_all("<MouseWheel>", self._on_wheel)

    def _on_canvas_width(self, event) -> None:
        self.canvas.itemconfigure(self.window_id, width=event.width)

    def _set_wheel(self, zone: str) -> None:
        self._wheel = zone

    def _on_wheel(self, event) -> None:
        steps = int(-1 * (event.delta / 120))
        if not steps:
            steps = -1 if event.delta > 0 else 1
        if self._wheel == "chips":
            self.chip_canvas.xview_scroll(steps, "units")
        else:
            self.canvas.yview_scroll(steps, "units")

    def _nudge_chips(self, steps: int) -> None:
        self.chip_canvas.xview_scroll(steps, "units")

    def _sync_chip_scroll(self, _event=None) -> None:
        self.chip_bar.update_idletasks()
        width = self.chip_bar.winfo_reqwidth()
        height = max(self.chip_bar.winfo_reqheight(), 48)
        self.chip_canvas.configure(scrollregion=(0, 0, width, height), height=height)
        self.chip_canvas.itemconfigure(self.chip_win, height=height)

    def _draw_chips(self) -> None:
        for child in self.chip_bar.winfo_children():
            child.destroy()
        self._chip("all", "All")
        for tid, title in self.topics:
            self._chip(tid, TOPIC_LABEL.get(tid, title))
        self._sync_chip_scroll()

    def _chip(self, tid: str, title: str) -> None:
        on = self.topic == tid
        bg = INK if on else RULE
        fg = PAPER if on else INK
        btn = Label(
            self.chip_bar,
            text=title,
            font=self.kicker_font,
            bg=bg,
            fg=fg,
            padx=14,
            pady=8,
            cursor="hand2",
        )
        btn.pack(side="left", padx=(0, 8), pady=6)
        btn.bind("<Button-1>", lambda _e, t=tid: self.set_topic(t))
        btn.bind("<Enter>", lambda _e: self._set_wheel("chips"))

    def set_topic(self, tid: str) -> None:
        self.topic = tid
        self.show_more = False
        self._draw_chips()
        self.render()

    def load_latest(self) -> None:
        path = latest_briefing()
        if path is None:
            self.stories = []
            self.issue_date = ""
            self.deck.configure(text="No briefing yet. Refresh to pull today’s stories.")
            self.render()
            return
        self.issue_date, self.stories = load_stories(path)
        self.render()

    def visible_stories(self) -> list[dict]:
        items = self.stories
        if self.topic != "all":
            items = [s for s in items if s.get("track") == self.topic]
        if not self.show_more:
            ranked = [s for s in items if int(s.get("score") or 0) > 0]
            if ranked:
                items = ranked
        return items

    def render(self) -> None:
        for child in self.inner.winfo_children():
            child.destroy()
        stories = self.visible_stories()
        total = len(self.stories)
        shown = len(stories)
        if self.issue_date:
            topic = "all sections" if self.topic == "all" else TOPIC_LABEL.get(self.topic, self.topic)
            extra = "" if self.show_more else " · top stories"
            self.deck.configure(
                text=f"{self.issue_date}  ·  {shown} stories in {topic}{extra}. Click a title to read."
            )
        if not stories:
            Label(
                self.inner,
                text="Nothing in this section yet. Try All, or refresh.",
                font=self.body_font,
                bg=PAPER,
                fg=MUTED,
                pady=40,
            ).pack()
            return

        current = None
        for story in stories:
            track = story.get("track") or ""
            if self.topic == "all" and track != current:
                current = track
                Label(
                    self.inner,
                    text=TOPIC_LABEL.get(track, track),
                    font=self.kicker_font,
                    bg=PAPER,
                    fg=TOPIC_COLOR.get(track, MUTED),
                    pady=10,
                    anchor="w",
                ).pack(fill="x", padx=12, pady=(18, 4))
            self._card(story)

        hidden = 0
        pool = self.stories if self.topic == "all" else [s for s in self.stories if s.get("track") == self.topic]
        if not self.show_more:
            hidden = len(pool) - len([s for s in pool if int(s.get("score") or 0) > 0])
        if hidden > 0:
            more = Label(
                self.inner,
                text=f"Show {hidden} more from this issue",
                font=self.link_font,
                bg=PAPER,
                fg=ACCENT,
                cursor="hand2",
                pady=18,
            )
            more.pack()
            more.bind("<Button-1>", lambda _e: self._show_more())

        footer = Label(
            self.inner,
            text=f"{total} stories in this issue",
            font=self.meta_font,
            bg=PAPER,
            fg=MUTED,
            pady=8,
        )
        footer.pack()
        self.canvas.yview_moveto(0)

    def _show_more(self) -> None:
        self.show_more = True
        self.render()

    def _card(self, story: dict) -> None:
        track = story.get("track") or ""
        color = TOPIC_COLOR.get(track, MUTED)
        card = Frame(self.inner, bg=CARD, highlightbackground=RULE, highlightthickness=1, padx=18, pady=14)
        card.pack(fill="x", padx=12, pady=6)

        Label(
            card,
            text=TOPIC_LABEL.get(track, track).upper(),
            font=self.kicker_font,
            bg=CARD,
            fg=color,
            anchor="w",
        ).pack(fill="x")

        title = story.get("title") or "(untitled)"
        headline = Label(
            card,
            text=title,
            font=self.story_font,
            bg=CARD,
            fg=INK,
            wraplength=860,
            justify="left",
            anchor="w",
            cursor="hand2",
        )
        headline.pack(fill="x", pady=(4, 2))
        url = story.get("url") or ""
        if url:
            headline.bind("<Button-1>", lambda _e, u=url: webbrowser.open(u))
            headline.bind("<Enter>", lambda _e, w=headline: w.configure(fg=ACCENT))
            headline.bind("<Leave>", lambda _e, w=headline: w.configure(fg=INK))

        source = story.get("source") or ""
        when = pretty_date(story.get("published") or "")
        meta = " · ".join(p for p in (source, when) if p)
        if meta:
            Label(card, text=meta, font=self.meta_font, bg=CARD, fg=MUTED, anchor="w").pack(fill="x")

        summary = (story.get("summary") or "").strip()
        if summary:
            Label(
                card,
                text=summary,
                font=self.body_font,
                bg=CARD,
                fg="#292524",
                wraplength=860,
                justify="left",
                anchor="w",
            ).pack(fill="x", pady=(8, 6))

        links = Frame(card, bg=CARD)
        links.pack(fill="x")
        if url:
            self._link(links, "Open", url)
        self._link(links, "Scholar", scholar_url(title))
        self._link(links, "Related papers", related_url(title))

    def _link(self, parent: Frame, text: str, url: str) -> None:
        lab = Label(parent, text=text, font=self.link_font, bg=CARD, fg=ACCENT, cursor="hand2")
        lab.pack(side="left", padx=(0, 16))
        lab.bind("<Button-1>", lambda _e, u=url: webbrowser.open(u))

    def refresh(self) -> None:
        if self.busy:
            return
        self.busy = True
        self.refresh_btn.configure(state="disabled")
        self.status.configure(text="Checking sources… this takes about a minute.")
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"

        def worker() -> None:
            try:
                self.proc = subprocess.Popen(
                    [sys.executable, str(RADAR), "fetch"],
                    cwd=str(ROOT),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=env,
                )
                assert self.proc.stdout is not None
                for _line in self.proc.stdout:
                    pass
                code = self.proc.wait()
                self.out_q.put(code)
            except Exception:
                self.out_q.put(1)

        threading.Thread(target=worker, daemon=True).start()

    def _poll(self) -> None:
        try:
            while True:
                code = self.out_q.get_nowait()
                self.busy = False
                self.proc = None
                self.refresh_btn.configure(state="normal")
                if code == 0:
                    self.status.configure(text="Updated.")
                    self.load_latest()
                else:
                    self.status.configure(text="Could not refresh. Try again.")
        except queue.Empty:
            pass
        self.root.after(120, self._poll)

    def on_close(self) -> None:
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
            except Exception:
                pass
        try:
            self.root.unbind_all("<MouseWheel>")
        except TclError:
            pass
        self.root.destroy()


def run_gui() -> None:
    if sys.platform == "win32":
        try:
            from ctypes import windll

            windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = Tk()
    try:
        ttk.Style().theme_use("vista")
    except TclError:
        pass
    Newsletter(root)
    root.mainloop()


if __name__ == "__main__":
    run_gui()
