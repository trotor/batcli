#!/usr/bin/env python3
"""
BatMUD Terminal Client
Yksinkertainen telnet-client BatMUD-peliin (bat.org:23)
"""

import asyncio
import curses
import sys
import re
from collections import deque
from pathlib import Path

import cmds
import keychain
from ansi import (
    DEFAULT_STYLE, carry_style, clean_escapes, parse_styles
)

# BatMUD palvelimen tiedot
HOST = "bat.org"
PORT = 23
VERSION = "0.15.1"

# Telnet protokolla konstantit
IAC = 255   # Interpret As Command
GA = 249    # Go Ahead (prompt marker)
EOR = 239   # End Of Record (prompt marker)
SB = 250    # Subnegotiation Begin
SE = 240    # Subnegotiation End
WILL = 251
WONT = 252
DO = 253
DONT = 254
TELOPT_EOR = 25  # End of Record option
TELOPT_ECHO = 1  # Echo option

# Kuinka pitkän keskeneräisen IAC-sekvenssin puskuroimme pakettirajan yli.
# Tätä pidempi ei ole kelvollista telnet-dataa, joten se tulkitaan tekstiksi.
TELNET_PARTIAL_MAX = 4096


# Telnet-komentojen nimet debug-tulostukseen
TELNET_NAMES = {
    255: 'IAC', 254: 'DONT', 253: 'DO', 252: 'WONT', 251: 'WILL',
    250: 'SB', 249: 'GA', 248: 'EL', 247: 'EC', 246: 'AYT',
    245: 'AO', 244: 'IP', 243: 'BRK', 242: 'DM', 241: 'NOP',
    240: 'SE', 239: 'EOR',
}

TELOPT_NAMES = {
    0: 'BINARY', 1: 'ECHO', 3: 'SGA', 24: 'TTYPE', 25: 'EOR',
    31: 'NAWS', 32: 'TSPEED', 33: 'RFLOW', 34: 'LINEMODE',
    39: 'NEWENV', 85: 'COMPRESS', 86: 'COMPRESS2', 201: 'GMCP',
}


def format_debug_bytes(data):
    """Muotoile raakadata luettavaan muotoon erikoismerkeillä"""
    result = []
    i = 0
    data_list = list(data)

    while i < len(data_list):
        b = data_list[i]

        if b == IAC and i + 1 < len(data_list):
            next_b = data_list[i + 1]

            if next_b in TELNET_NAMES:
                cmd_name = TELNET_NAMES[next_b]

                # Jos on WILL/WONT/DO/DONT, näytä myös optio
                if next_b in (WILL, WONT, DO, DONT) and i + 2 < len(data_list):
                    opt = data_list[i + 2]
                    opt_name = TELOPT_NAMES.get(opt, str(opt))
                    result.append(f"[IAC {cmd_name} {opt_name}]")
                    i += 3
                else:
                    result.append(f"[IAC {cmd_name}]")
                    i += 2
            else:
                result.append(f"[IAC {next_b}]")
                i += 2
        elif b == 27:  # ESC
            result.append("[ESC]")
            i += 1
        elif b == 10:
            result.append("[LF]")
            i += 1
        elif b == 13:
            result.append("[CR]")
            i += 1
        elif b == 8:
            result.append("[BS]")
            i += 1
        elif b < 32 or b == 127:
            result.append(f"[{b}]")
            i += 1
        else:
            # Tavallinen merkki (b on aina 0-255, joten chr() ei voi heittää)
            result.append(chr(b))
            i += 1

    return "".join(result)


def parse_env_value(value):
    """Poista .env-arvosta lainausmerkit ja perässä oleva kommentti.

    Kommentti alkaa vasta välilyönnin jälkeisestä #:sta, jotta esimerkiksi
    salasana abc#123 säilyy kokonaisena.
    """
    value = value.strip()
    if value[:1] in ('"', "'"):
        end = value.find(value[0], 1)
        if end > 0:
            return value[1:end]
    value = re.split(r'(?:^|\s)#', value, maxsplit=1)[0]
    return value.strip().strip('"').strip("'")


def load_env():
    """Lataa .env tiedosto"""
    # resolve() seuraa symlinkit todelliseen sijaintiin
    env_path = Path(__file__).resolve().parent / ".env"
    env_vars = {}

    if env_path.exists():
        with open(env_path, 'r') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    key, _, value = line.partition('=')
                    env_vars[key.strip()] = parse_env_value(value)

    return env_vars

def _to_curses_rgb(value):
    """Muunna 0-255 RGB-arvo curses-asteikolle 0-1000."""
    return max(0, min(1000, round(value * 1000 / 255)))


# Väriteemat. Jokainen teema määrittää 8 perusvärin RGB-arvot (0-255)
# järjestyksessä: musta, punainen, vihreä, keltainen, sininen, magenta,
# syaani, valkoinen - sekä status barin värit. Palettivärit otetaan käyttöön
# curses.init_color():lla vain päätteillä jotka tukevat värien muuttamista
# (esim. iTerm2); muuten käytetään päätteen omia värejä.
THEMES = {
    "default": {
        "status_fg": curses.COLOR_WHITE,
        "status_bg": curses.COLOR_BLUE,
        "colors": [
            (0, 0, 0), (205, 0, 0), (0, 205, 0), (205, 205, 0),
            (0, 0, 238), (205, 0, 205), (0, 205, 205), (229, 229, 229),
        ],
    },
    "matrix": {
        "status_fg": curses.COLOR_BLACK,
        "status_bg": curses.COLOR_GREEN,
        "colors": [
            (0, 0, 0), (0, 90, 0), (0, 255, 0), (0, 180, 0),
            (0, 110, 0), (0, 140, 0), (0, 200, 0), (180, 255, 180),
        ],
    },
    "amber": {
        "status_fg": curses.COLOR_BLACK,
        "status_bg": curses.COLOR_YELLOW,
        "colors": [
            (0, 0, 0), (255, 120, 0), (255, 176, 0), (255, 200, 0),
            (200, 120, 0), (255, 140, 0), (255, 190, 70), (255, 210, 140),
        ],
    },
    "solarized": {
        "status_fg": curses.COLOR_WHITE,
        "status_bg": curses.COLOR_BLUE,
        "colors": [
            (7, 54, 66), (220, 50, 47), (133, 153, 0), (181, 137, 0),
            (38, 139, 210), (211, 54, 130), (42, 161, 152), (238, 232, 213),
        ],
    },
}


def _brighten(rgb):
    """Kirkas versio teeman perusväristä (värit 8-15)."""
    return tuple(round(c + (255 - c) * 0.45) for c in rgb)


# Miten korostettu valkoinen (lihavoitu valkoinen tai oletusväri) näytetään.
# Pelkkä lihavointi ei riitä: monessa fontissa (esim. Monaco) ei ole lihavaa
# leikkausta, ja päätteen oletusväri on usein jo lähes valkoinen.
HIGHLIGHT_MODES = ("background", "bright", "yellow", "underline", "off")
HIGHLIGHT_BG = 238      # tummanharmaa
HIGHLIGHT_YELLOW = 229  # vaalea keltainen

# curses.color_pair() mahtuu attribuuttiin vain pariin 255 asti
STATUS_PAIR = 16
FIRST_DYNAMIC_PAIR = 17
LAST_PAIR = 255


class BatClient:
    colors = 8                    # Päätteen värimäärä, selviää __init__:ssä
    highlight = "background"      # Valkoisen korostustapa
    server_style = DEFAULT_STYLE  # Palvelimen auki jättämä väri
    current_target = None         # (host, port) johon viimeksi yhdistettiin

    def __init__(self, stdscr):
        self.stdscr = stdscr
        self.running = True
        self.input_buffer = ""
        self.cursor_pos = 0  # Kursorin paikka input_bufferissa
        self.output_lines = deque(maxlen=10000)
        self.scroll_offset = 0
        self.unseen_rows = 0  # Vierityksen aikana kertynyt uusi tuloste (näyttöriveinä)
        self.reader = None
        self.writer = None
        self.command_history = deque(maxlen=100)
        self.history_index = -1
        self.mud_prompt = ""  # MUD:n lähettämä prompt (IAC GA/EOR jälkeen)
        self.partial_line = ""  # Keskeneräinen rivi (ei vielä \n tai IAC GA/EOR)
        self.telnet_partial = b""  # Pakettirajalle katkennut IAC-sekvenssi
        self.debug_mode = False  # Debug-tila näyttää raakadatan
        self.version = VERSION  # Versio helppiä varten
        self.log_file = None  # Lokitiedosto (avattu file handle)
        self.log_filename = None  # Lokitiedoston polku
        self.user_aliases = {}  # Käyttäjän aliakset {nimi: komento}
        self.echo_off = False  # Salasanatila (TELOPT ECHO)
        self.input_capture = None  # Kaappaa seuraavan syöterivin (callback)
        self.input_hidden = False  # Piilota syöte kaappauksen ajaksi
        self.input_prompt = None  # Kaappauksen oma kehote
        self.exit_message = None  # Viesti joka näytetään ohjelman lopussa

        # Auto-reconnect tila
        self.reconnecting = False  # Onko uudelleenyhdistys käynnissä
        self.reconnect_attempt = 0  # Nykyinen yritysnumero
        self.reconnect_task = None  # Uudelleenyhdistys-task
        self.intentional_disconnect = False  # True kun käyttäjä katkaisi (/disconnect)
        self.reconnect_max_attempts = 6  # Montako kertaa yritetään
        self.reconnect_base_delay = 2  # Ensimmäinen viive (s)
        self.reconnect_max_delay = 30  # Backoffin maksimi (s)

        # Lataa .env asetukset
        self.env = load_env()
        self.username = self.env.get('BATMUD_USER', '')
        self.password = self.resolve_password()
        self.auto_log = self.env.get('AUTO_LOG', '').lower() == 'true'
        self.log_dir = self.env.get('LOG_DIR', '')
        self.status_emoji = self.env.get('STATUS_EMOJI', '').lower() == 'true'
        self.theme_name = self.env.get('THEME', 'default').strip().lower() or 'default'
        # Auto-reconnect päällä oletuksena, pois jos AUTO_RECONNECT=false
        self.auto_reconnect = self.env.get('AUTO_RECONNECT', 'true').strip().lower() != 'false'

        # Curses asetukset
        curses.start_color()
        curses.use_default_colors()

        self.colors = curses.COLORS
        self.color_pairs = {}  # {(fg, bg): väripari}, täyttyy tarpeen mukaan
        self.set_highlight(self.env.get('HIGHLIGHT', ''))

        # Luo väriparit: pari (väri+1) näyttää curses-värin (0-7)
        self.setup_color_pairs()

        # Ota väriteema käyttöön (status bar + mahdolliset palettivärit)
        self.apply_theme(self.theme_name, announce=False)

        curses.halfdelay(1)  # Palauta get_wch():stä 100ms jälkeen
        self.stdscr.keypad(True)
        curses.curs_set(1)
        # Edellinen ohjelma (esim. herdr-panessa) voi jättää hiiriraportoinnin
        # päälle, jolloin hiiren liikkeet tulisivat syötteeseen roskana.
        # mousemask(0) ei auta: ncurses nollaa vain itse päälle laittamansa.
        # curses.putp jäisi C-puskuriin, joten kirjoitetaan suoraan.
        sys.stdout.write('\x1b[?1003l\x1b[?1002l\x1b[?1000l\x1b[?1006l')
        sys.stdout.flush()

        self.setup_windows()

    def setup_windows(self):
        """Luo ikkunat: output ylhäällä, input alhaalla"""
        self.height, self.width = self.stdscr.getmaxyx()

        # Output-ikkuna (kaikki paitsi 2 viimeistä riviä)
        self.output_win = curses.newwin(self.height - 2, self.width, 0, 0)
        self.output_win.scrollok(True)
        self.output_win.idlok(True)

        # Status bar
        self.status_win = curses.newwin(1, self.width, self.height - 2, 0)
        self.status_win.bkgd(' ', curses.color_pair(STATUS_PAIR))

        # Input-ikkuna (viimeinen rivi)
        self.input_win = curses.newwin(1, self.width, self.height - 1, 0)
        self.input_win.keypad(True)

    def setup_color_pairs(self):
        """Luo väriparit 1-8: pari (c+1) näyttää curses-värin c (0-7)."""
        for c in range(8):
            curses.init_pair(c + 1, c, -1)

    def list_themes(self):
        """Palauta saatavilla olevat teemanimet aakkosjärjestyksessä."""
        return sorted(THEMES.keys())

    def apply_theme(self, name, announce=True):
        """
        Ota väriteema käyttöön.

        Args:
            name: Teeman nimi
            announce: Tulostetaanko ilmoitus ja päivitetäänkö näyttö

        Returns:
            bool: True jos teema löytyi ja otettiin käyttöön
        """
        name = (name or "").strip().lower()
        theme = THEMES.get(name)
        if theme is None:
            if announce:
                self.add_output(f"*** Tuntematon teema: {name} ***\n")
            return False

        self.theme_name = name

        # Status barin värit (toimivat ilman init_coloria)
        status_fg = theme.get("status_fg", curses.COLOR_WHITE)
        status_bg = theme.get("status_bg", curses.COLOR_BLUE)
        try:
            curses.init_pair(STATUS_PAIR, status_fg, status_bg)
        except curses.error:
            pass
        if getattr(self, "status_win", None):
            self.status_win.bkgd(' ', curses.color_pair(STATUS_PAIR))

        # Palettivärit otetaan käyttöön init_color():lla. Käynnistyksessä
        # "default"-teemaa EI sovelleta, jotta päätteen oma väriskeema säilyy;
        # /theme default palauttaa vakio-xterm-värit.
        colors = theme.get("colors")
        if colors and (announce or name != "default"):
            if curses.can_change_color():
                palette = list(colors)
                if self.colors >= 16:
                    palette += [_brighten(rgb) for rgb in colors]
                for idx, (r, g, b) in enumerate(palette):
                    try:
                        curses.init_color(idx, _to_curses_rgb(r),
                                          _to_curses_rgb(g), _to_curses_rgb(b))
                    except curses.error:
                        pass
            elif announce:
                self.add_output(
                    "*** Pääte ei tue värien muuttamista - vain status barin "
                    "värit vaihtuivat ***\n"
                )

        if announce:
            self.add_output(f"*** Teema: {name} ***\n")
            self.refresh_output()
            self.refresh_status()
            self.refresh_input()
        return True

    def set_highlight(self, mode):
        """Vaihda valkoisen korostustapa. Palauttaa False jos tapa on tuntematon."""
        mode = mode.strip().lower()
        if mode not in HIGHLIGHT_MODES:
            return False
        self.highlight = mode
        return True

    def pair_attr(self, fg, bg):
        """Hae tai luo väripari. Oletusvärit (-1, -1) eivät tarvitse paria."""
        if fg < 0 and bg < 0:
            return 0
        if bg < 0 and fg < 8:
            return curses.color_pair(fg + 1)
        pair = self.color_pairs.get((fg, bg))
        if pair is None:
            pair = FIRST_DYNAMIC_PAIR + len(self.color_pairs)
            if pair > min(LAST_PAIR, curses.COLOR_PAIRS - 1):
                return 0  # Parit lopussa - näytä teksti oletusvärillä
            try:
                curses.init_pair(pair, fg, bg)
            except curses.error:
                return 0
            self.color_pairs[(fg, bg)] = pair
        return curses.color_pair(pair)

    def style_attr(self, style):
        """Muunna palvelimen pyytämä tyyli curses-attribuutiksi."""
        fg, bg = style.fg, style.bg
        bold = style.bold or 8 <= fg <= 15
        underline = style.underline

        if self.colors < 16:
            # Kirkkaita värejä ei ole: perusväri ja lihavointi
            fg = fg - 8 if 8 <= fg <= 15 else fg
            bg = bg - 8 if 8 <= bg <= 15 else bg
        elif bold and self.highlight != "off":
            if 0 <= fg <= 7:
                fg += 8
            if fg in (-1, 15) and bg < 0 and not style.reverse:
                fg = 15
                if self.highlight == "background":
                    bg = HIGHLIGHT_BG if self.colors >= 256 else 8
                elif self.highlight == "yellow":
                    fg = HIGHLIGHT_YELLOW if self.colors >= 256 else 11
                elif self.highlight == "underline":
                    underline = True

        # Väri jota pääte ei tunne -> oletusväri
        fg = fg if fg < self.colors else -1
        bg = bg if bg < self.colors else -1

        attr = curses.A_NORMAL | self.pair_attr(fg, bg)
        if bold:
            attr |= curses.A_BOLD
        if underline:
            attr |= curses.A_UNDERLINE
        if style.reverse:
            attr |= curses.A_REVERSE
        return attr

    def parse_ansi(self, text):
        """Parsii ANSI-koodit ja palauttaa listan (teksti, attribuutit) pareja"""
        return [(part, self.style_attr(style))
                for part, style in parse_styles(text)]

    def wrap_segments(self, segments, width):
        """Jaa parse_ansi():n palat näyttöriveihin, joiden leveys on enintään width.

        Args:
            segments: lista (teksti, attribuutti) -pareja
            width: rivin maksimileveys merkkeinä

        Returns:
            Lista riveistä, joista kukin on lista (teksti, attribuutti) -pareja.
            Tyhjä rivi palautuu tyhjänä listana, jotta se säilyy näytöllä.
        """
        if width < 1:
            width = 1

        # Puretaan merkeiksi: näin katkaisukohta lasketaan näytettävästä
        # tekstistä ja attribuutit seuraavat mukana jatkoriveille.
        chars = []
        attrs = []
        for text, attr in segments:
            for ch in text:
                if ch == '\t':
                    # Curses levittää sarkaimen sarakkeeseen 8:n välein, joten
                    # levitetään se jo tässä, muuten leveys lasketaan väärin
                    pad = 8 - (len(chars) % 8)
                    chars.extend(' ' * pad)
                    attrs.extend([attr] * pad)
                else:
                    chars.append(ch)
                    attrs.append(attr)

        if not chars:
            return [[]]

        def make_row(start, end):
            """Kokoa merkit takaisin paloiksi yhdistäen samat attribuutit"""
            row = []
            i = start
            while i < end:
                j = i
                while j < end and attrs[j] == attrs[i]:
                    j += 1
                row.append((''.join(chars[i:j]), attrs[i]))
                i = j
            return row

        rows = []
        total = len(chars)
        start = 0
        while start < total:
            end = start + width
            if end >= total:
                rows.append(make_row(start, total))
                break

            # Etsi sanaraja: välilyönti katkaisukohdassa tai sitä ennen
            brk = end if chars[end] == ' ' else -1
            if brk < 0:
                for i in range(end - 1, start - 1, -1):
                    if chars[i] == ' ':
                        brk = i
                        break

            if brk <= start:
                # Sana on riviä pidempi -> kova katkaisu
                rows.append(make_row(start, end))
                start = end
            else:
                rows.append(make_row(start, brk))
                # Ohita katkaisukohdan välilyönnit, jotta jatkorivi alkaa sanasta
                while brk < total and chars[brk] == ' ':
                    brk += 1
                start = brk

        return rows

    def build_display_rows(self, width, max_rows=None):
        """Rakenna näyttörivit output_linesista uusimmasta päästä alkaen.

        Args:
            width: rivin maksimileveys merkkeinä
            max_rows: kerätään enintään näin monta riviä lopusta (None = kaikki)

        Returns:
            Lista näyttöriveistä vanhimmasta uusimpaan.
        """
        rows = []
        for line in reversed(self.output_lines):
            rows[:0] = self.wrap_segments(self.parse_ansi(line), width)
            if max_rows is not None and len(rows) >= max_rows:
                break

        if max_rows is not None and len(rows) > max_rows:
            rows = rows[len(rows) - max_rows:]

        return rows

    def count_display_rows(self, lines):
        """Montako näyttöriviä annetut loogiset rivit vievät nykyisellä leveydellä.

        Rivitys otetaan huomioon: yksi pitkä rivi voi olla monta näyttöriviä.
        """
        width = self.width - 1
        return sum(
            len(self.wrap_segments(self.parse_ansi(line), width))
            for line in lines
        )

    def max_scroll_offset(self):
        """Suurin sallittu scroll_offset näyttöriveinä.

        Käy koko puskurin läpi, joten sopii vain kertaluontoiseen käyttöön
        (Home). Toistuvassa vierityksessä anna refresh_output():n rajata arvo.
        """
        output_height = self.height - 2
        total_rows = len(self.build_display_rows(self.width - 1))
        return max(0, total_rows - output_height)

    def add_output(self, text):
        """Lisää tekstiä output-ikkunaan"""
        # Poista CR (telnet käyttää CR+LF, meille riittää LF)
        text = clean_escapes(text.replace('\r', ''))

        # Kirjoita lokiin (ilman ANSI-koodeja)
        if self.log_file:
            try:
                clean_text = self.strip_ansi(text)
                self.log_file.write(clean_text)
                self.log_file.flush()
            except Exception:
                pass  # Älä kaada ohjelmaa loggausvirheeseen

        # Käsittele rivinvaihdot
        lines = text.split('\n')

        # Jos teksti päättyi \n, viimeinen elementti on tyhjä - älä lisää sitä
        if lines and lines[-1] == '':
            lines = lines[:-1]

        new_lines = []
        for line in lines:
            # Poista muut kontrollimerkit paitsi ANSI (ESC)
            clean_line = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1a\x1c-\x1f]', '', line)
            self.output_lines.append(clean_line)
            new_lines.append(clean_line)

        # Jos käyttäjä lukee vanhempaa tekstiä, pidä näkymä paikallaan sen
        # sijaan että uusi tuloste työntäisi sitä ylöspäin
        if self.scroll_offset > 0 and new_lines:
            added = self.count_display_rows(new_lines)
            self.scroll_offset += added
            self.unseen_rows += added

        self.refresh_output()

    def refresh_output(self):
        """Päivitä output-ikkuna"""
        self.output_win.erase()

        output_height = self.height - 2

        # Pitkät rivit wrapataan, joten haetaan näyttörivejä sen verran kuin
        # ruudulle mahtuu plus scrollauksen verran taaksepäin
        rows = self.build_display_rows(
            self.width - 1,
            max_rows=output_height + self.scroll_offset
        )

        # Älä anna scrollin jäädä puskurin ulkopuolelle (esim. ikkunan koon
        # muuttuessa tai kun rivit wrappautuvat eri tavalla)
        max_offset = max(0, len(rows) - output_height)
        if self.scroll_offset > max_offset:
            self.scroll_offset = max_offset

        # Alalaidassa ei ole lukematonta - kaikki vierityspolut kulkevat tästä
        if self.scroll_offset == 0:
            self.unseen_rows = 0

        end = len(rows) - self.scroll_offset
        start = max(0, end - output_height)

        for i, row in enumerate(rows[start:end]):
            col = 0
            for text, attr in row:
                if col >= self.width - 1:
                    break
                try:
                    self.output_win.addstr(i, col, text, attr)
                except curses.error:
                    pass
                col += len(text)

        self.output_win.noutrefresh()

    def refresh_status(self):
        """Päivitä status bar"""
        self.status_win.erase()

        # Näytä yhteyden tila
        if self.reconnecting:
            conn_status = f"RECONNECTING {self.reconnect_attempt}/{self.reconnect_max_attempts}"
        elif self.reader is not None and self.writer is not None:
            conn_status = "CONNECTED"
        else:
            conn_status = "DISCONNECTED"

        status = f" BatCLI {VERSION} | {conn_status}"
        if self.log_file:
            status += " | 📝" if self.status_emoji else " | LOG"
        if self.debug_mode:
            status += " | 🐛" if self.status_emoji else " | DBG"
        if self.scroll_offset > 0:
            status += f" | ↑{self.scroll_offset}"
            if self.unseen_rows > 0:
                status += f" | +{self.unseen_rows} uutta"
        # Täytä koko rivi välilyönneillä jotta tausta on yhtenäinen
        status = status.ljust(self.width - 1)
        try:
            self.status_win.addstr(0, 0, status, curses.color_pair(STATUS_PAIR) | curses.A_BOLD)
        except curses.error:
            pass
        self.status_win.noutrefresh()

    def refresh_scroll(self):
        """Piirrä tulostealue ja statusrivi vierityksen jälkeen.

        Sisältää doupdate():n - ilman sitä vieritys ei näkyisi ennen kuin
        jotain muuta tapahtuu (esim. palvelimelta tulee dataa).
        """
        self.refresh_output()
        self.refresh_status()
        curses.doupdate()

    def strip_ansi(self, text):
        """Poista ANSI-koodit tekstistä"""
        return re.sub(r'\x1b\[[0-9;]*m', '', text)

    def get_prompt_display_length(self):
        """Laske promptin näyttöpituus (ilman ANSI-koodeja)"""
        return len(self.strip_ansi(self.mud_prompt))

    def refresh_input(self):
        """Päivitä input-ikkuna MUD-promptilla"""
        self.input_win.erase()

        # Kaappauksen oma kehote ohittaa MUD:n promptin
        if self.input_prompt:
            try:
                self.input_win.addstr(0, 0, self.input_prompt[:self.width - 1])
            except curses.error:
                pass
            prompt_len = len(self.input_prompt[:self.width - 1])
        elif self.mud_prompt:
            # Näytä prompt väreineen
            prompt_col = 0
            parsed = self.parse_ansi(self.mud_prompt)
            for text, attr in parsed:
                try:
                    max_len = self.width - prompt_col - 1
                    text = text[:max_len]
                    self.input_win.addstr(0, prompt_col, text, attr)
                    prompt_col += len(text)
                except curses.error:
                    pass
            prompt_len = prompt_col
        else:
            prompt = "> "
            try:
                self.input_win.addstr(0, 0, prompt)
            except curses.error:
                pass
            prompt_len = len(prompt)

        available_width = self.width - prompt_len - 1

        try:
            # Salasanatilassa ei näytetä syötettä
            if self.echo_off or self.input_hidden:
                self.input_win.move(0, prompt_len)
            else:
                # Laske mikä osa bufferista näytetään
                # Varmista että kursori on aina näkyvissä
                if self.cursor_pos < available_width:
                    # Kursori mahtuu näkyviin alusta
                    start = 0
                    visible_input = self.input_buffer[:available_width]
                    cursor_screen_pos = self.cursor_pos
                else:
                    # Scrollaa niin että kursori näkyy
                    start = self.cursor_pos - available_width + 1
                    visible_input = self.input_buffer[start:start + available_width]
                    cursor_screen_pos = available_width - 1

                self.input_win.addstr(0, prompt_len, visible_input)
                self.input_win.move(0, prompt_len + cursor_screen_pos)
        except curses.error:
            pass
        self.input_win.touchwin()  # Merkitse ikkuna muuttuneeksi
        self.input_win.refresh()

    def request_input(self, prompt, callback, hidden=False):
        """Ohjaa seuraava syöterivi callbackille palvelimen sijaan.

        Args:
            prompt: Kehote joka näytetään syöterivillä
            callback: async-funktio joka saa kirjoitetun tekstin
            hidden: True piilottaa syötteen (salasanat)
        """
        self.input_prompt = prompt
        self.input_capture = callback
        self.input_hidden = hidden
        self.input_buffer = ""
        self.cursor_pos = 0
        self.refresh_input()

    async def deliver_captured_input(self):
        """Anna kirjoitettu rivi odottavalle callbackille ja palauta tila."""
        callback = self.input_capture
        value = self.input_buffer

        # Nollaa tila ennen callbackia, jotta se voi pyytää uuden syötteen
        self.input_capture = None
        self.input_hidden = False
        self.input_prompt = None
        self.input_buffer = ""
        self.cursor_pos = 0
        self.refresh_input()

        if callback:
            await callback(value)

    def resolve_password(self):
        """Hae salasana: avainnippu ensin, sitten .env.

        Avainnippu on ensisijainen, mutta .env:n BATMUD_PASS jää toimimaan
        jotta vanhat asennukset eivät hajoa.
        """
        stored = keychain.get_password(self.username)
        if stored:
            return stored
        return self.env.get('BATMUD_PASS', '')

    def resolve_host_port(self):
        """Palauta (host, port) .env:stä tai oletukset (bat.org:23)."""
        host = self.env.get('BATMUD_HOST', '').strip() or HOST
        port_str = self.env.get('BATMUD_PORT', '').strip()
        try:
            port = int(port_str) if port_str else PORT
        except ValueError:
            port = PORT
        return host, port

    def close_connection(self):
        """Sulje mahdollinen yhteys ja nollaa yhteystila."""
        if self.writer:
            try:
                self.writer.close()
            except Exception:
                pass
        self.reader = None
        self.writer = None

    def begin_session(self, host, port):
        """Nollaa edellisen yhteyden tila, kun uusi yhteys on muodostettu.

        Muuten esim. kesken salasanan syötön katkennut yhteys jättäisi syötteen
        piiloon ja vanha keskeneräinen rivi sotkisi uuden yhteyden alun.
        """
        self.current_target = (host, port)
        self.partial_line = ""
        self.telnet_partial = b""
        self.mud_prompt = ""
        if self.echo_off and not self.input_capture:
            # Kesken jäänyt salasana ei saa tulla näkyviin
            self.input_buffer = ""
            self.cursor_pos = 0
        self.echo_off = False
        self.server_style = DEFAULT_STYLE
        self.refresh_input()

    async def connect(self):
        """Yhdistä BatMUD-palvelimeen"""
        host, port = self.resolve_host_port()
        self.add_output(f"*** Yhdistetään palvelimeen {host}:{port}... ***\n")
        curses.doupdate()  # Päivitä näyttö heti
        try:
            # Yhteyden muodostus timeoutilla (10 sekuntia)
            self.reader, self.writer = await asyncio.wait_for(
                asyncio.open_connection(host, port),
                timeout=10.0
            )
            self.begin_session(host, port)
            self.add_output("*** TCP-yhteys muodostettu, odotetaan palvelimen vastausta... ***\n")
            curses.doupdate()  # Päivitä näyttö heti

            # Odota ensimmäistä dataa palvelimelta (15 sekuntia)
            try:
                first_data = await asyncio.wait_for(
                    self.reader.read(1024),
                    timeout=15.0
                )
                if not first_data:
                    self.close_connection()
                    self.add_output("*** Palvelin sulki yhteyden - BatMUD saattaa olla alhaalla ***\n")
                    return False

                # Palvelin vastasi - käsittele ensimmäinen data
                self.add_output("*** Yhteys muodostettu! ***\n")
                self.intentional_disconnect = False

                # Käsittele saatu data normaalisti
                if self.debug_mode:
                    debug_str = format_debug_bytes(first_data)
                    self.add_output(f"[DEBUG] {debug_str}\n")

                text, prompt_detected = self.handle_telnet(first_data)
                self.process_server_text(text, prompt_detected)

                # Statusrivi näyttäisi muuten DISCONNECTED kunnes palvelimelta
                # tulee seuraava paketti
                self.refresh_status()

                return True

            except asyncio.TimeoutError:
                self.close_connection()
                self.add_output("*** Palvelin ei vastaa - BatMUD saattaa olla alhaalla ***\n")
                return False

        except asyncio.TimeoutError:
            self.close_connection()
            self.add_output("*** Yhteysaikakatkaisu - palvelimeen ei saatu yhteyttä ***\n")
            return False
        except ConnectionRefusedError:
            self.close_connection()
            self.add_output("*** Yhteys evätty - palvelin ei hyväksy yhteyksiä ***\n")
            return False
        except OSError as e:
            self.close_connection()
            self.add_output(f"*** Verkkovirhe: {e} ***\n")
            return False
        except Exception as e:
            self.close_connection()
            self.add_output(f"*** Yhteysvirhe: {e} ***\n")
            return False

    def log_directory(self):
        """Lokikansio: LOG_DIR tai oletuksena logs/ ohjelman kansiossa."""
        if self.log_dir:
            return Path(self.log_dir).expanduser()
        return Path(__file__).resolve().parent / "logs"

    def start_auto_log(self):
        """Käynnistä automaattinen loggaus jos asetettu .env:ssä."""
        # Uudelleenyhdistäessä sama loki jatkuu
        if not self.auto_log or self.log_file:
            return

        from datetime import datetime

        logs_dir = self.log_directory()

        # Luo tiedostonimi
        timestamp = datetime.now().strftime("%Y%m%d%H%M")
        log_path = logs_dir / f"{timestamp}.log"

        try:
            logs_dir.mkdir(parents=True, exist_ok=True)
            self.log_file = open(log_path, 'a', encoding='utf-8')
            self.log_filename = str(log_path)

            start_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            self.log_file.write(f"\n{'='*60}\n")
            self.log_file.write(f"Automaattinen loggaus aloitettu: {start_time}\n")
            self.log_file.write(f"{'='*60}\n\n")
            self.log_file.flush()

            self.add_output(f"*** Auto-log: {log_path} ***\n")
        except Exception as e:
            self.add_output(f"*** Auto-log virhe: {e} ***\n")

    def is_own_server(self):
        """Onko yhteys asetusten palvelimeen (.env tai oletus)."""
        if self.current_target is None:
            return False
        host, port = self.current_target
        own_host, own_port = self.resolve_host_port()
        return (host.lower(), port) == (own_host.lower(), own_port)

    async def auto_login(self):
        """Automaattinen kirjautuminen .env tiedoista"""
        if self.username and not self.is_own_server():
            # Tunnus ja salasana kuuluvat vain omalle palvelimelle
            self.add_output(
                "*** Eri palvelin kuin asetuksissa - automaattista "
                "kirjautumista ei tehdä ***\n"
            )
            return
        if not self.username:
            return

        # Kirjautuminen kuuluu tälle yhteydelle: jos yhteys vaihtuu odotuksen
        # aikana, loppua ei saa lähettää uudelle palvelimelle
        writer = self.writer
        if self.password:
            self.add_output("*** Automaattinen kirjautuminen... ***\n")
        # Odota hetki että palvelin on valmis
        await asyncio.sleep(1.0)
        if self.writer is not writer:
            return
        await self.send_command(self.username)
        if self.password:
            await asyncio.sleep(0.5)
            if self.writer is not writer:
                return
            await self.send_command(self.password, is_password=True)

    def cancel_reconnect(self):
        """Peruuta käynnissä oleva uudelleenyhdistys."""
        self.reconnecting = False
        self.reconnect_attempt = 0
        if self.reconnect_task and not self.reconnect_task.done():
            self.reconnect_task.cancel()
        self.reconnect_task = None

    def handle_connection_lost(self, reason, reconnect=True):
        """
        Käsittele katkennut yhteys. Käynnistää tarvittaessa uudelleenyhdistyksen.

        Args:
            reason: Syy joka näytetään käyttäjälle
            reconnect: Yritetäänkö yhdistää automaattisesti uudelleen
        """
        self.close_connection()

        # Käyttäjän tarkoituksellinen katkaisu - älä meluta äläkä yhdistä
        if self.intentional_disconnect:
            self.refresh_status()
            return

        self.add_output(f"\n*** {reason} ***\n")
        self.refresh_status()
        curses.doupdate()

        if (reconnect and self.auto_reconnect and not self.reconnecting
                and self.running):
            self.reconnect_task = asyncio.create_task(self.reconnect_loop())

    async def reconnect_loop(self):
        """Yritä yhdistää uudelleen kasvavalla viiveellä (exponential backoff)."""
        self.reconnecting = True
        delay = self.reconnect_base_delay
        try:
            for attempt in range(1, self.reconnect_max_attempts + 1):
                if self.intentional_disconnect or not self.running:
                    break

                self.reconnect_attempt = attempt
                self.refresh_status()
                self.add_output(
                    f"*** Yhdistetään uudelleen {delay}s kuluttua "
                    f"({attempt}/{self.reconnect_max_attempts})... ***\n"
                )
                curses.doupdate()

                await asyncio.sleep(delay)

                # Tilanne saattoi muuttua viiveen aikana
                if (self.intentional_disconnect or not self.running
                        or self.reader is not None):
                    break

                # Sama palvelin kuin ennen katkosta, myös /connect <host> <port>
                host, port = self.current_target or self.resolve_host_port()
                try:
                    self.reader, self.writer = await asyncio.wait_for(
                        asyncio.open_connection(host, port),
                        timeout=10.0
                    )
                    self.begin_session(host, port)
                    self.intentional_disconnect = False
                    self.reconnecting = False
                    self.reconnect_attempt = 0
                    self.add_output("*** Yhteys muodostettu uudelleen! ***\n")
                    self.refresh_status()
                    curses.doupdate()
                    # Kirjaudu tarvittaessa uudelleen
                    asyncio.create_task(self.auto_login())
                    return
                except Exception as e:
                    self.reader = None
                    self.writer = None
                    self.add_output(f"*** Uudelleenyhdistys epäonnistui: {e} ***\n")
                    curses.doupdate()
                    delay = min(delay * 2, self.reconnect_max_delay)
        except asyncio.CancelledError:
            return
        finally:
            self.reconnecting = False
            self.reconnect_attempt = 0

        # Kaikki yritykset epäonnistuivat
        if self.reader is None and not self.intentional_disconnect and self.running:
            self.refresh_status()
            self.add_output(
                "*** Automaattinen uudelleenyhdistys luovutti. Käytä /connect. ***\n"
            )
            curses.doupdate()

    def process_server_text(self, text, prompt_detected):
        """Käsittele palvelimelta tullut teksti.

        Tulostaa valmiit rivit, pitää keskeneräisen rivin tallessa seuraavaa
        pakettia varten ja poimii promptin syöteriville. Sekä connect() että
        read_from_server() käyttävät tätä, jotta polut eivät ajaudu erilleen.

        Args:
            text: Telnet-komennoista puhdistettu teksti
            prompt_detected: Tuliko datan mukana IAC GA/EOR
        """
        def carry(part):
            """Jatka edelliseltä riviltä auki jäänyttä väriä"""
            part, self.server_style = carry_style(part, self.server_style)
            return part

        # Yhdistä edellinen keskeneräinen rivi
        text = self.partial_line + text
        self.partial_line = ""

        if prompt_detected:
            # Etsi viimeinen rivinvaihto - sen jälkeinen teksti on prompt
            last_newline = text.rfind('\n')
            if last_newline >= 0:
                # Tulosta kaikki ennen promptia
                self.add_output(carry(text[:last_newline + 1]))
                # Tallenna prompt
                self.mud_prompt = clean_escapes(carry(text[last_newline + 1:]))
            else:
                # Ei rivinvaihtoja - koko teksti on prompt
                self.mud_prompt = clean_escapes(carry(text))
            self.refresh_input()
        else:
            # Tarkista onko keskeneräinen rivi (ei pääty \n)
            if text and not text.endswith('\n'):
                last_newline = text.rfind('\n')
                if last_newline >= 0:
                    self.add_output(carry(text[:last_newline + 1]))
                    self.partial_line = text[last_newline + 1:]
                else:
                    self.partial_line = text
            else:
                self.add_output(carry(text))

    async def read_from_server(self):
        """Lue dataa palvelimelta"""
        try:
            while self.running:
                # Tarkista onko yhteys olemassa
                if self.reader is None or self.writer is None:
                    await asyncio.sleep(0.1)
                    continue

                try:
                    data = await asyncio.wait_for(
                        self.reader.read(4096),
                        timeout=0.1
                    )
                    if not data:
                        self.handle_connection_lost("Yhteys katkennut")
                        continue

                    # Debug: näytä raakadata luettavassa muodossa
                    if self.debug_mode:
                        debug_str = format_debug_bytes(data)
                        self.add_output(f"[DEBUG] {debug_str}\n")

                    # Käsittele telnet-komennot (IAC)
                    text, prompt_detected = self.handle_telnet(data)

                    # Debug: näytä prompt-tila
                    if self.debug_mode and prompt_detected:
                        self.add_output(f"[DEBUG] >>> PROMPT DETECTED <<<\n")

                    self.process_server_text(text, prompt_detected)

                    self.refresh_status()
                    curses.doupdate()

                except asyncio.TimeoutError:
                    pass
                except (ConnectionResetError, BrokenPipeError, OSError) as e:
                    # Verkkovirhe -> pysy hengissä ja yritä yhdistää uudelleen
                    self.handle_connection_lost(f"Yhteys katkesi: {e}")
                    continue
                except Exception as e:
                    # Tuntematon virhe -> katkaise, mutta älä yritä loputtomasti
                    self.handle_connection_lost(f"Yhteysvirhe: {e}", reconnect=False)
                    continue
        except asyncio.CancelledError:
            pass

    def handle_telnet(self, raw_data):
        """Käsittele telnet-protokollan komennot ja tunnista promptit"""
        result = []
        prompt_detected = False
        i = 0
        # Edellisen paketin lopusta jäänyt keskeneräinen sekvenssi jatkuu tästä
        data = list(self.telnet_partial) + list(raw_data)
        self.telnet_partial = b""
        pending = None  # Tämän paketin lopusta jäävä keskeneräinen sekvenssi

        while i < len(data):
            if data[i] == IAC:
                if i + 1 >= len(data):
                    # Pelkkä IAC paketin lopussa - loput tulee seuraavassa
                    pending = data[i:]
                    break

                next_byte = data[i + 1]

                if next_byte == IAC:  # Escaped IAC
                    result.append(IAC)
                    i += 2

                elif next_byte == GA:  # Go Ahead - prompt marker
                    prompt_detected = True
                    i += 2

                elif next_byte == EOR:  # End of Record - prompt marker
                    prompt_detected = True
                    i += 2

                elif next_byte in (WILL, WONT, DO, DONT):
                    if i + 2 >= len(data):
                        # Optiotavu tulee vasta seuraavassa paketissa
                        pending = data[i:]
                        break

                    cmd = next_byte
                    opt = data[i + 2]

                    if cmd == DO:
                        if opt == TELOPT_EOR:
                            # Hyväksy EOR - vastaa WILL
                            response = bytes([IAC, WILL, TELOPT_EOR])
                        else:
                            # Muut - vastaa WONT
                            response = bytes([IAC, WONT, opt])
                        if self.writer:
                            self.writer.write(response)

                    elif cmd == WILL:
                        if opt == TELOPT_EOR:
                            # Hyväksy EOR - vastaa DO
                            response = bytes([IAC, DO, TELOPT_EOR])
                        elif opt == TELOPT_ECHO:
                            # Palvelin hoitaa echon (salasana) - vastaa DO
                            response = bytes([IAC, DO, TELOPT_ECHO])
                            self.echo_off = True
                        else:
                            # Muut - vastaa DONT
                            response = bytes([IAC, DONT, opt])
                        if self.writer:
                            self.writer.write(response)

                    elif cmd == WONT:
                        if opt == TELOPT_ECHO:
                            # Palvelin ei enää hoida echoa - vastaa DONT
                            response = bytes([IAC, DONT, TELOPT_ECHO])
                            self.echo_off = False
                            if self.writer:
                                self.writer.write(response)

                    i += 3

                elif next_byte == SB:  # Subnegotiation - ohita
                    # Etsi SE
                    end = -1
                    j = i + 2
                    while j < len(data) - 1:
                        if data[j] == IAC and data[j + 1] == SE:
                            end = j + 2
                            break
                        j += 1
                    if end < 0:
                        # Ei päättynyt tässä paketissa
                        pending = data[i:]
                        break
                    i = end

                else:
                    i += 2
            else:
                result.append(data[i])
                i += 1

        if pending is not None:
            if len(pending) <= TELNET_PARTIAL_MAX:
                self.telnet_partial = bytes(pending)
            else:
                # Näin pitkä keskeneräinen sekvenssi ei ole kelvollista
                # telnet-dataa - tulkitse tekstiksi jottei tuloste katoa
                result.extend(pending)

        return bytes(result).decode('iso-8859-1', errors='replace'), prompt_detected

    async def handle_client_command(self, cmd):
        """Käsittele client-komento. Palauttaa False jos pitää lopettaa."""
        parts = cmd.split(maxsplit=1)
        cmd_name = parts[0][1:].lower()  # Poista / alusta
        args = parts[1] if len(parts) > 1 else ""

        # Sisäänrakennetut komennot (quit, debug)
        if cmd_name == 'quit':
            self.add_output("*** Suljetaan client... ***\n")
            self.running = False
            return False

        elif cmd_name == 'debug':
            args_lower = args.lower()
            if args_lower == 'on':
                self.debug_mode = True
                self.add_output("*** Debug-tila ON ***\n")
                self.refresh_status()
            elif args_lower == 'off':
                self.debug_mode = False
                self.add_output("*** Debug-tila OFF ***\n")
                self.refresh_status()
            else:
                self.add_output("*** Käyttö: /debug on | /debug off ***\n")

        else:
            # Etsi komento moduuleista ja luo instanssi
            command = cmds.create_command(cmd_name, self)
            if command:
                result = await command.execute(args)
                if result is False:
                    return False
            else:
                self.add_output(f"*** Tuntematon komento: /{cmd_name} - kirjoita /help ***\n")

        self.refresh_output()
        self.refresh_status()
        return True

    async def send_command(self, cmd, is_password=False):
        """Lähetä komento palvelimelle.

        Args:
            cmd: Lähetettävä komento
            is_password: True kun kutsuja tietää lähettävänsä salasanan.
                Silloin komentoa ei talleteta historiaan riippumatta siitä
                onko palvelin ehtinyt neuvotella ECHO-option päälle.
        """
        if self.writer is None or self.reader is None:
            self.add_output("\n*** Ei yhteyttä palvelimelle - käytä /connect ***\n")
            return

        try:
            # Merkki jota latin-1 ei tunne (esim. €) lähtee ?-merkkinä, ja
            # tavu 255 (ÿ) on kahdennettava, ettei se ole telnet-komento
            data = (cmd + "\n").encode('iso-8859-1', errors='replace')
            self.writer.write(data.replace(b'\xff', b'\xff\xff'))
            await self.writer.drain()

            # Lisää komento historiaan (ei salasanoja)
            if cmd.strip() and not self.echo_off and not is_password:
                self.command_history.append(cmd)
                self.history_index = -1
        except Exception as e:
            self.add_output(f"\nLähetysvirhe: {e}\n")
            self.reader = None
            self.writer = None
            self.refresh_status()

    def expand_alias(self, cmd):
        """Laajenna alias jos löytyy."""
        if not cmd or not self.user_aliases:
            return cmd

        # Tarkista onko ensimmäinen sana alias
        parts = cmd.split(maxsplit=1)
        first_word = parts[0]

        if first_word in self.user_aliases:
            alias_cmd = self.user_aliases[first_word]
            # Jos oli argumentteja, lisää ne aliaksen perään
            if len(parts) > 1:
                return f"{alias_cmd} {parts[1]}"
            return alias_cmd

        return cmd

    async def handle_input(self):
        """Käsittele käyttäjän syöte"""
        try:
            while self.running:
                try:
                    # Käytä get_wch() unicode-tukeen
                    try:
                        key = self.input_win.get_wch()
                    except curses.error:
                        # halfdelay timeout - anna muille tehtäville aikaa
                        await asyncio.sleep(0)
                        continue

                    # get_wch palauttaa joko int (erikoisnäppäin) tai str (merkki)
                    if isinstance(key, str):
                        char = key
                        keycode = ord(char)
                    else:
                        char = None
                        keycode = key

                    if keycode == curses.KEY_RESIZE:
                        self.setup_windows()
                        self.refresh_output()
                        self.refresh_status()
                        self.refresh_input()

                    elif keycode in (curses.KEY_ENTER, 10, 13):  # Enter
                        if self.input_capture:
                            # Komento odottaa syötettä - älä lähetä palvelimelle
                            await self.deliver_captured_input()
                            self.refresh_output()
                            # Callbackin viestit jäisivät muuten piirtämättä
                            curses.doupdate()
                            continue

                        cmd = self.input_buffer.strip()

                        if cmd.startswith('//'):
                            # // -> lähetä palvelimelle yhdellä /
                            await self.send_command(cmd[1:])
                        elif cmd.startswith('/'):
                            # Client-komento
                            if not await self.handle_client_command(cmd):
                                break  # /quit
                        else:
                            # Lähetä palvelimelle (myös tyhjä rivi)
                            expanded = self.expand_alias(cmd) if cmd else ""
                            await self.send_command(expanded)

                        self.input_buffer = ""
                        self.cursor_pos = 0
                        self.scroll_offset = 0
                        self.refresh_output()
                        self.refresh_status()
                        self.refresh_input()  # Viimeisenä: piirtää myös muut

                    elif keycode in (curses.KEY_BACKSPACE, 127, 8):  # Backspace
                        if self.cursor_pos > 0:
                            self.input_buffer = (
                                self.input_buffer[:self.cursor_pos - 1] +
                                self.input_buffer[self.cursor_pos:]
                            )
                            self.cursor_pos -= 1
                            self.refresh_input()

                    elif keycode == curses.KEY_DC:  # Delete
                        if self.cursor_pos < len(self.input_buffer):
                            self.input_buffer = (
                                self.input_buffer[:self.cursor_pos] +
                                self.input_buffer[self.cursor_pos + 1:]
                            )
                            self.refresh_input()

                    elif keycode == curses.KEY_LEFT:  # Nuoli vasemmalle - kursori vasemmalle
                        if self.cursor_pos > 0:
                            self.cursor_pos -= 1
                            self.refresh_input()

                    elif keycode == curses.KEY_RIGHT:  # Nuoli oikealle - kursori oikealle
                        if self.cursor_pos < len(self.input_buffer):
                            self.cursor_pos += 1
                            self.refresh_input()

                    elif keycode == curses.KEY_UP:  # Nuoli ylös - rivin alkuun
                        self.cursor_pos = 0
                        self.refresh_input()

                    elif keycode == curses.KEY_DOWN:  # Nuoli alas - rivin loppuun
                        self.cursor_pos = len(self.input_buffer)
                        self.refresh_input()

                    elif keycode == 16:  # Ctrl-P - edellinen historia
                        if self.command_history:
                            if self.history_index < len(self.command_history) - 1:
                                self.history_index += 1
                                self.input_buffer = self.command_history[-(self.history_index + 1)]
                                self.cursor_pos = len(self.input_buffer)
                                self.refresh_input()

                    elif keycode == 14:  # Ctrl-N - seuraava historia
                        if self.history_index > 0:
                            self.history_index -= 1
                            self.input_buffer = self.command_history[-(self.history_index + 1)]
                            self.cursor_pos = len(self.input_buffer)
                        elif self.history_index == 0:
                            self.history_index = -1
                            self.input_buffer = ""
                            self.cursor_pos = 0
                        self.refresh_input()

                    elif keycode == 1:  # Ctrl-A - rivin alkuun
                        self.cursor_pos = 0
                        self.refresh_input()

                    elif keycode == 5:  # Ctrl-E - rivin loppuun
                        self.cursor_pos = len(self.input_buffer)
                        self.refresh_input()

                    elif keycode == 21:  # Ctrl-U - tyhjennä rivi
                        self.input_buffer = ""
                        self.cursor_pos = 0
                        self.refresh_input()

                    elif keycode == 11:  # Ctrl-K - poista kursorista loppuun
                        self.input_buffer = self.input_buffer[:self.cursor_pos]
                        self.refresh_input()

                    elif keycode == curses.KEY_PPAGE:  # Page Up - scroll
                        # refresh_output rajaa ylisuuren arvon, joten tässä ei
                        # tarvitse käydä koko puskuria läpi ylärajan laskemiseksi
                        self.scroll_offset += (self.height - 3)
                        self.refresh_scroll()

                    elif keycode == curses.KEY_NPAGE:  # Page Down - scroll
                        self.scroll_offset = max(0, self.scroll_offset - (self.height - 3))
                        self.refresh_scroll()

                    elif keycode == curses.KEY_HOME:  # Home - scroll alkuun
                        self.scroll_offset = self.max_scroll_offset()
                        self.refresh_scroll()

                    elif keycode == curses.KEY_END:  # End - scroll loppuun
                        self.scroll_offset = 0
                        self.refresh_scroll()

                    elif keycode == 27:  # ESC - ei tehdä mitään (tai voi poistua)
                        pass

                    elif char is not None and char.isprintable():  # Unicode-merkki
                        self.input_buffer = (
                            self.input_buffer[:self.cursor_pos] +
                            char +
                            self.input_buffer[self.cursor_pos:]
                        )
                        self.cursor_pos += 1
                        self.refresh_input()

                except curses.error:
                    await asyncio.sleep(0.01)

        except asyncio.CancelledError:
            pass

    async def run(self):
        """Pääsilmukka"""
        self.refresh_output()
        self.refresh_status()
        self.refresh_input()

        # Yritä yhdistää alkuun, mutta jatka vaikka epäonnistuisi
        if await self.connect():
            # Aloita automaattinen loggaus jos määritelty
            self.start_auto_log()
            # Käynnistä auto-login
            asyncio.create_task(self.auto_login())
        else:
            self.add_output("\n")
            self.add_output("*** Alkuyhteys epäonnistui ***\n")
            self.add_output("Voit yhdistää palvelimelle komennolla /connect\n")

        # Piirrä heti - muuten viestit näkyisivät vasta seuraavan näppäimen jälkeen
        curses.doupdate()

        # Käynnistä tehtävät (pyörivät vaikka ei yhteyttä)
        self.read_task = asyncio.create_task(self.read_from_server())
        input_task = asyncio.create_task(self.handle_input())

        try:
            await asyncio.gather(self.read_task, input_task)
        except asyncio.CancelledError:
            pass
        finally:
            self.read_task.cancel()
            input_task.cancel()
            if self.reconnect_task and not self.reconnect_task.done():
                self.reconnect_task.cancel()

            if self.writer:
                self.writer.close()
                try:
                    await self.writer.wait_closed()
                except Exception:
                    pass


exit_message = None


def main(stdscr):
    """Main wrapper curses:lle"""
    global exit_message
    client = BatClient(stdscr)
    asyncio.run(client.run())
    exit_message = client.exit_message


if __name__ == "__main__":
    try:
        curses.wrapper(main)
        if exit_message:
            print(f"\n{exit_message}")
    except KeyboardInterrupt:
        pass
    except Exception as e:
        print(f"Virhe: {e}")
        sys.exit(1)
