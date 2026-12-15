#!/usr/bin/env python3
"""
CLI TUI RSS Reader (Zero-Dependency Standard Library)
Controls:
  Up/Down or j/k : Navigate headlines
  Left/Right or Tab : Switch between Feeds and Articles
  Enter / o      : Open selected article in default web browser
  r              : Refresh current feed
  a              : Add a new RSS feed URL
  q              : Quit
"""

import curses
import html
import re
import textwrap
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import List


@dataclass
class Article:
    title: str
    link: str
    published: str
    summary: str


DEFAULT_FEEDS = [
    ("Ars Technica", "https://feeds.arstechnica.com/arstechnica/technology-lab"),
    ("Hacker News", "https://hnrss.org/frontpage"),
    ("The Verge", "https://www.theverge.com/rss/index.xml"),
    ("BBC Tech", "http://feeds.bbci.co.uk/news/technology/rss.xml"),
]


def clean_html(raw: str) -> str:
    if not raw:
        return "No summary available."
    text = re.sub(r"<[^>]+>", " ", raw)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def fetch_feed(url: str) -> List[Article]:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (CLI-RSS-Reader/1.0)"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        xml_data = resp.read()

    root = ET.fromstring(xml_data)
    articles: List[Article] = []

    # Support both RSS 2.0 (<item>) and Atom (<entry>)
    items = root.findall(".//item")
    if items:
        for item in items[:30]:
            title = (item.findtext("title") or "Untitled").strip()
            link = (item.findtext("link") or "").strip()
            pub = (item.findtext("pubDate") or "").strip()
            desc = item.findtext("description") or ""
            articles.append(Article(clean_html(title), link, pub, clean_html(desc)))
    else:
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        entries = root.findall(".//atom:entry", ns) or root.findall(".//entry")
        for entry in entries[:30]:
            title = (
                entry.findtext("atom:title", default="", namespaces=ns)
                or entry.findtext("title")
                or "Untitled"
            ).strip()
            link_el = entry.find("atom:link", ns) or entry.find("link")
            link = link_el.attrib.get("href", "") if link_el is not None else ""
            pub = (
                entry.findtext("atom:updated", default="", namespaces=ns)
                or entry.findtext("updated")
                or ""
            ).strip()
            summary = (
                entry.findtext("atom:summary", default="", namespaces=ns)
                or entry.findtext("atom:content", default="", namespaces=ns)
                or entry.findtext("summary")
                or ""
            )
            articles.append(Article(clean_html(title), link, pub, clean_html(summary)))

    return articles


def prompt_input(stdscr, prompt_text: str) -> str:
    h, w = stdscr.getmaxyx()
    curses.echo()
    curses.curs_set(1)
    stdscr.attron(curses.color_pair(4))
    stdscr.addstr(h - 1, 0, " " * (w - 1))
    stdscr.addstr(h - 1, 1, prompt_text)
    stdscr.attroff(curses.color_pair(4))
    stdscr.refresh()
    val = stdscr.getstr(h - 1, len(prompt_text) + 1, w - len(prompt_text) - 3)
    curses.noecho()
    curses.curs_set(0)
    return val.decode("utf-8", errors="ignore").strip()


def main(stdscr):
    curses.curs_set(0)
    curses.start_color()
    curses.use_default_colors()

    # Color pairs
    curses.init_pair(1, curses.COLOR_BLACK, curses.COLOR_CYAN)    # Active selection
    curses.init_pair(2, curses.COLOR_CYAN, -1)                     # Accent / Borders
    curses.init_pair(3, curses.COLOR_YELLOW, -1)                   # Metadata / Date
    curses.init_pair(4, curses.COLOR_WHITE, curses.COLOR_BLUE)     # Top/Bottom bars
    curses.init_pair(5, curses.COLOR_GREEN, -1)                    # Status / Active pane

    feeds = list(DEFAULT_FEEDS)
    feed_idx = 0
    article_idx = 0
    article_scroll = 0
    active_pane = 1  # 0 = Feeds sidebar, 1 = Articles list
    articles: List[Article] = []
    status_msg = "Loading feed..."

    def reload_current_feed():
        nonlocal articles, article_idx, article_scroll, status_msg
        name, url = feeds[feed_idx]
        status_msg = f"Fetching {name}..."
        draw_ui()
        try:
            articles = fetch_feed(url)
            article_idx = 0
            article_scroll = 0
            status_msg = f"Loaded {len(articles)} articles from {name}"
        except Exception as exc:
            articles = []
            status_msg = f"Error loading {name}: {exc}"

    def draw_ui():
        stdscr.erase()
        h, w = stdscr.getmaxyx()
        if h < 14 or w < 50:
            stdscr.addstr(0, 0, "Terminal too small. Resize to at least 50x14.")
            stdscr.refresh()
            return

        # Top Header Bar
        header = f" RSS-CLI READER  |  Feed: {feeds[feed_idx][0]} "
        stdscr.attron(curses.color_pair(4) | curses.A_BOLD)
        stdscr.addstr(0, 0, header.ljust(w - 1)[: w - 1])
        stdscr.attroff(curses.color_pair(4) | curses.A_BOLD)

        # Layout dimensions
        sidebar_w = max(20, min(28, w // 4))
        main_w = w - sidebar_w
        content_h = h - 2
        list_h = max(6, int(content_h * 0.58))
        preview_h = content_h - list_h

        # --- LEFT PANE: FEEDS ---
        feed_win = stdscr.derwin(content_h, sidebar_w, 1, 0)
        feed_win.attron(curses.color_pair(5 if active_pane == 0 else 2))
        feed_win.box()
        feed_win.attroff(curses.color_pair(5 if active_pane == 0 else 2))
        feed_win.addstr(0, 2, " FEEDS ", curses.A_BOLD)

        for idx, (fname, _) in enumerate(feeds[: content_h - 2]):
            y = idx + 1
            label = f" {fname}"[: sidebar_w - 2].ljust(sidebar_w - 2)
            if idx == feed_idx:
                style = curses.color_pair(1) | curses.A_BOLD if active_pane == 0 else curses.A_REVERSE
                feed_win.addstr(y, 1, label, style)
            else:
                feed_win.addstr(y, 1, label)

        # --- RIGHT TOP PANE: ARTICLES ---
        art_win = stdscr.derwin(list_h, main_w, 1, sidebar_w)
        art_win.attron(curses.color_pair(5 if active_pane == 1 else 2))
        art_win.box()
        art_win.attroff(curses.color_pair(5 if active_pane == 1 else 2))
        art_win.addstr(0, 2, f" HEADLINES ({len(articles)}) ", curses.A_BOLD)

        visible_rows = list_h - 2
        if articles:
            for row in range(visible_rows):
                idx = article_scroll + row
                if idx >= len(articles):
                    break
                art = articles[idx]
                line = f" {idx + 1:02d}. {art.title}"[: main_w - 2].ljust(main_w - 2)
                if idx == article_idx:
                    style = curses.color_pair(1) | curses.A_BOLD if active_pane == 1 else curses.A_REVERSE
                    art_win.addstr(row + 1, 1, line, style)
                else:
                    art_win.addstr(row + 1, 1, line)
        else:
            art_win.addstr(2, 2, "No articles loaded.", curses.A_DIM)

        # --- RIGHT BOTTOM PANE: ARTICLE PREVIEW ---
        prev_win = stdscr.derwin(preview_h, main_w, 1 + list_h, sidebar_w)
        prev_win.attron(curses.color_pair(2))
        prev_win.box()
        prev_win.attroff(curses.color_pair(2))
        prev_win.addstr(0, 2, " PREVIEW ", curses.A_BOLD)

        if articles and 0 <= article_idx < len(articles):
            sel = articles[article_idx]
            inner_w = max(10, main_w - 4)
            cur_y = 1

            # Title
            for line in textwrap.wrap(sel.title, inner_w)[:2]:
                if cur_y < preview_h - 1:
                    prev_win.addstr(cur_y, 2, line, curses.A_BOLD)
                    cur_y += 1

            # Link & Date
            if cur_y < preview_h - 1 and sel.link:
                prev_win.addstr(cur_y, 2, sel.link[:inner_w], curses.color_pair(3))
                cur_y += 1

            # Summary body
            if cur_y < preview_h - 1:
                cur_y += 1
            for line in textwrap.wrap(sel.summary, inner_w):
                if cur_y >= preview_h - 1:
                    break
                prev_win.addstr(cur_y, 2, line)
                cur_y += 1

        # Bottom Status & Keybindings Bar
        footer = f" [↑/↓] Move  [Tab] Pane  [Enter] Open  [r] Refresh  [a] Add Feed  [q] Quit | {status_msg}"
        stdscr.attron(curses.color_pair(4))
        stdscr.addstr(h - 1, 0, footer.ljust(w - 1)[: w - 1])
        stdscr.attroff(curses.color_pair(4))

        stdscr.refresh()

    reload_current_feed()

    while True:
        draw_ui()
        key = stdscr.getch()
        h, _ = stdscr.getmaxyx()
        visible_rows = max(1, int((h - 2) * 0.58) - 2)

        if key in (ord("q"), ord("Q")):
            break
        elif key in (9, curses.KEY_LEFT, curses.KEY_RIGHT):  # Tab or Left/Right
            active_pane = 1 - active_pane
        elif key in (curses.KEY_UP, ord("k")):
            if active_pane == 0 and feed_idx > 0:
                feed_idx -= 1
                reload_current_feed()
            elif active_pane == 1 and article_idx > 0:
                article_idx -= 1
                if article_idx < article_scroll:
                    article_scroll = article_idx
        elif key in (curses.KEY_DOWN, ord("j")):
            if active_pane == 0 and feed_idx < len(feeds) - 1:
                feed_idx += 1
                reload_current_feed()
            elif active_pane == 1 and article_idx < len(articles) - 1:
                article_idx += 1
                if article_idx >= article_scroll + visible_rows:
                    article_scroll = article_idx - visible_rows + 1
        elif key in (10, 13, curses.KEY_ENTER, ord("o")):
            if active_pane == 0:
                active_pane = 1
            elif articles and articles[article_idx].link:
                webbrowser.open(articles[article_idx].link)
                status_msg = "Opened link in browser."
        elif key in (ord("r"), ord("R")):
            reload_current_feed()
        elif key in (ord("a"), ord("A")):
            new_url = prompt_input(stdscr, "RSS Feed URL: ")
            if new_url:
                new_name = prompt_input(stdscr, "Feed Label: ") or new_url[:18]
                feeds.append((new_name, new_url))
                feed_idx = len(feeds) - 1
                reload_current_feed()


if __name__ == "__main__":
    curses.wrapper(main)