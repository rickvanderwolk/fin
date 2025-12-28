import requests
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse
import curses
import os
import webbrowser

VERSION = "0.0-dev"

os.environ.setdefault('ESCDELAY', '0')

MAX_SIZE = 500_000

HEADERS = {
    "User-Agent": f"Fin/{VERSION}",
    "Accept": "text/html",
}

class Browser:
    def __init__(self):
        self.url = ""
        self.links = []           # [(href, text, title), ...]
        self.history = []
        self.lines = []           # [(text, color), ...]
        self.page_backup = []
        self.scroll = 0
        self.input_buf = ""
        self.mode = "nav"         # nav, input, links, search, linknum
        self.msg = ""
        self.search_term = ""
        self.search_matches = []  # line indices
        self.search_idx = 0

    def fetch(self, url):
        if not url.startswith("http"):
            url = "https://" + url

        r = requests.get(url, headers=HEADERS, timeout=5, stream=True)
        r.raise_for_status()

        # Read limited content, then close
        content = r.raw.read(MAX_SIZE, decode_content=True)
        r.close()

        if self.url:
            self.history.append(self.url)
        self.url = url

        # Decode
        try:
            return content.decode(r.encoding or 'utf-8', errors='ignore')
        except:
            return content.decode('utf-8', errors='ignore')

    def parse(self, html):
        # Use lxml if available (faster), fallback to html.parser
        try:
            soup = BeautifulSoup(html, "lxml")
        except:
            soup = BeautifulSoup(html, "html.parser")

        # Remove junk
        for t in soup(["script", "style", "nav", "footer", "aside", "noscript", "svg", "iframe"]):
            t.decompose()

        # Links
        self.links = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if href.startswith(("#", "javascript:", "mailto:")):
                continue
            href = urljoin(self.url, href)
            txt = a.get_text().strip()[:35]
            title = a.get("title", "")[:35]
            self.links.append((href, txt, title))
            if txt:
                a.replace_with(f"[{len(self.links)}] {txt}")

        # Headers
        for tag in soup.find_all("h1"):
            txt = tag.get_text().strip().upper()
            tag.replace_with(f"\n━━ {txt} ━━\n")
        for tag in soup.find_all("h2"):
            txt = tag.get_text().strip()
            tag.replace_with(f"\n── {txt} ──\n")
        for tag in soup.find_all(["h3", "h4", "h5", "h6"]):
            txt = tag.get_text().strip()
            tag.replace_with(f"\n▸ {txt}\n")

        text = soup.get_text("\n")

        lines = []
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            if line.startswith("━━"):
                lines.append((line, 1))  # h1 groen
            elif line.startswith("──"):
                lines.append((line, 2))  # h2 cyan
            elif line.startswith("▸"):
                lines.append((line, 2))  # h3 cyan
            elif line.startswith("[") and "]" in line[:5]:
                lines.append((line, 4))  # link magenta
            else:
                lines.append((line, 0))  # normaal
        return lines

    def go(self, url):
        try:
            self.msg = "..."
            html = self.fetch(url)
            self.lines = self.parse(html)
            self.page_backup = self.lines[:]
            self.scroll = 0
            self.mode = "nav"
            self.search_term = ""  # clear search
            self.search_matches = []
            self.msg = f"{len(self.links)} links"
        except Exception as e:
            self.msg = str(e)[:40]

    def back(self):
        if self.mode == "links":
            self.lines = self.page_backup[:]
            self.scroll = 0
            self.mode = "nav"
        elif self.history:
            url = self.history.pop()
            self.url = ""
            self.go(url)

    def show_links(self):
        self.page_backup = self.lines[:]
        self.lines = [("LINKS", 1), ("", 0)]
        for i, (href, txt, title) in enumerate(self.links, 1):
            self.lines.append((f"[{i}] {txt or '-'}", 4))
            self.lines.append((f"    {href[:60]}", 3))
            if title:
                self.lines.append((f"    {title}", 0))
        self.scroll = 0
        self.mode = "links"

    def search(self, term):
        """Find lines containing term"""
        self.search_term = term.lower()
        self.search_matches = []
        for i, (txt, _) in enumerate(self.lines):
            if self.search_term in txt.lower():
                self.search_matches.append(i)
        self.search_idx = 0
        if self.search_matches:
            self.scroll = self.search_matches[0]
            self.msg = f"Match 1/{len(self.search_matches)}"
        else:
            self.msg = "No matches"

    def search_next(self):
        if self.search_matches:
            self.search_idx = (self.search_idx + 1) % len(self.search_matches)
            self.scroll = self.search_matches[self.search_idx]
            self.msg = f"Match {self.search_idx + 1}/{len(self.search_matches)}"

    def open_in_browser(self):
        if self.url:
            webbrowser.open(self.url)
            self.msg = "Opened in browser"

    def draw(self, scr):
        scr.erase()
        h, w = scr.getmaxyx()
        vh = h - 2  # viewport height

        # Content
        for i in range(vh):
            idx = self.scroll + i
            if idx < len(self.lines):
                txt, col = self.lines[idx]
                try:
                    # Highlight search matches
                    if self.search_term and idx in self.search_matches:
                        scr.addnstr(i, 0, txt, w-1, curses.color_pair(6))
                    else:
                        scr.addnstr(i, 0, txt, w-1, curses.color_pair(col))
                except:
                    pass

        # Status
        pct = "100%" if len(self.lines) <= vh else f"{min(99, self.scroll * 100 // max(1, len(self.lines) - vh))}%"
        status = f" {self.url[:w-30]}  {pct}  {self.msg}"
        try:
            scr.addnstr(h-2, 0, status, w-1, curses.A_REVERSE)
        except:
            pass

        # Help
        if self.mode == "input":
            scr.addnstr(h-1, 0, f" > {self.input_buf}_", w-1, curses.color_pair(5))
        elif self.mode == "search":
            scr.addnstr(h-1, 0, f" /{self.input_buf}_", w-1, curses.color_pair(5))
        elif self.mode == "linknum":
            scr.addnstr(h-1, 0, f" link: {self.input_buf}_  (enter=open, esc=cancel)", w-1, curses.color_pair(5))
        elif self.mode == "links":
            scr.addnstr(h-1, 0, " #=open  esc=back  o=browser  q=quit", w-1, curses.A_DIM)
        else:
            scr.addnstr(h-1, 0, " jk=scroll t/b=top/btm #=link l=links /=search o=browser :=url esc=back", w-1, curses.A_DIM)

    def key(self, k):
        h = curses.LINES - 2

        # Esc = cancel/back (layered)
        if k == 27:
            if self.mode in ("input", "search", "linknum"):
                # Cancel input
                self.mode = "nav"
                self.input_buf = ""
            elif self.mode == "links":
                # Close links view
                self.lines = self.page_backup[:]
                self.scroll = 0
                self.mode = "nav"
            elif self.search_term:
                # Clear search first
                self.search_term = ""
                self.search_matches = []
                self.msg = "Search cleared"
            else:
                # Then go back
                self.back()
            return True

        # Input mode (url)
        if self.mode == "input":
            if k == 10 and self.input_buf:
                self.go(self.input_buf)
                self.input_buf = ""
                self.mode = "nav"
            elif k in (127, curses.KEY_BACKSPACE):
                self.input_buf = self.input_buf[:-1]
            elif 32 <= k <= 126:
                self.input_buf += chr(k)
            return True

        # Search mode
        if self.mode == "search":
            if k == 10:
                if self.input_buf:
                    self.search(self.input_buf)
                self.input_buf = ""
                self.mode = "nav"
            elif k in (127, curses.KEY_BACKSPACE):
                self.input_buf = self.input_buf[:-1]
            elif 32 <= k <= 126:
                self.input_buf += chr(k)
            return True

        # Link number mode (for 10+)
        if self.mode == "linknum":
            if k == 10 and self.input_buf:
                n = int(self.input_buf)
                if 1 <= n <= len(self.links):
                    self.go(self.links[n-1][0])
                else:
                    self.msg = f"Invalid: 1-{len(self.links)}"
                self.input_buf = ""
                self.mode = "nav"
            elif k in (127, curses.KEY_BACKSPACE):
                self.input_buf = self.input_buf[:-1]
            elif ord('0') <= k <= ord('9'):
                self.input_buf += chr(k)
            return True

        # Navigation
        if k == ord('q'):
            return False
        elif k in (ord('j'), curses.KEY_DOWN):
            self.scroll = min(self.scroll + 1, max(0, len(self.lines) - h))
        elif k in (ord('k'), curses.KEY_UP):
            self.scroll = max(0, self.scroll - 1)
        elif k == ord(' '):
            self.scroll = min(self.scroll + h, max(0, len(self.lines) - h))
        elif k == ord('t'):
            self.scroll = 0
        elif k == ord('b'):
            self.scroll = max(0, len(self.lines) - h)
        elif k == ord(':'):
            self.mode = "input"
            self.input_buf = ""
        elif k == ord('/'):
            self.mode = "search"
            self.input_buf = ""
        elif k == ord('n'):
            self.search_next()
        elif k == ord('o'):
            self.open_in_browser()
        elif k == ord('l') and self.mode == "nav":
            self.show_links()
        elif k == ord('g'):
            # g = enter link number
            self.mode = "linknum"
            self.input_buf = ""
        elif k == ord('0'):
            if self.url:
                p = urlparse(self.url)
                self.go(f"{p.scheme}://{p.netloc}")
        elif ord('1') <= k <= ord('9'):
            n = k - ord('0')
            if 1 <= n <= len(self.links):
                self.go(self.links[n-1][0])
            elif len(self.links) > 9:
                # Start linknum mode with this digit
                self.mode = "linknum"
                self.input_buf = chr(k)
        return True

    def run(self, scr):
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_GREEN, -1)
        curses.init_pair(2, curses.COLOR_CYAN, -1)
        curses.init_pair(3, 8, -1)  # dim
        curses.init_pair(4, curses.COLOR_MAGENTA, -1)
        curses.init_pair(5, curses.COLOR_YELLOW, -1)
        curses.init_pair(6, curses.COLOR_BLACK, curses.COLOR_YELLOW)  # search highlight
        curses.curs_set(0)
        scr.nodelay(True)  # Non-blocking input

        self.lines = [
            ("", 0),
            (f"━━ FIN v{VERSION} ━━", 1),
            ("", 0),
            ("j/k        scroll", 0),
            ("t/b        top/bottom", 0),
            ("space      page down", 0),
            ("", 0),
            ("[0]        homepage", 4),
            ("[1]-[9]    open link", 4),
            ("g          go to link #", 4),
            ("l          list links", 0),
            ("", 0),
            ("/          search", 0),
            ("n          next match", 0),
            ("", 0),
            (":          enter url", 0),
            ("o          open in browser", 0),
            ("esc        back/cancel", 0),
            ("q          quit", 0),
            ("", 0),
            ("▸ Type URL to start", 2),
        ]
        self.page_backup = self.lines[:]
        self.mode = "input"  # Start in input mode for speed

        while True:
            self.draw(scr)
            scr.refresh()
            k = scr.getch()
            if k != -1 and not self.key(k):
                break


if __name__ == "__main__":
    curses.wrapper(Browser().run)
