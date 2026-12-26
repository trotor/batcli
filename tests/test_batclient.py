"""
Yksikkötestit BatCLI:n puhtaalle logiikalle.

Nämä testit eivät vaadi curses-päätettä eivätkä verkkoyhteyttä: BatClient
luodaan ilman __init__:iä (ei curses-alustusta) ja testattavat metodit
käsittelevät vain dataa.

Aja:
    python3 -m unittest discover -s tests
    # tai
    python3 tests/test_batclient.py
"""

import os
import sys
import unittest
import unittest.mock
from collections import deque

# Lisää projektin juuri importtipolkuun
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import curses  # noqa: E402

import ansi  # noqa: E402
import batclient  # noqa: E402
import keychain  # noqa: E402
from batclient import BatClient, format_debug_bytes, THEMES, _to_curses_rgb  # noqa: E402


def make_client():
    """Luo BatClient ilman __init__:iä (ei curses-alustusta)."""
    c = BatClient.__new__(BatClient)
    c.writer = None
    c.echo_off = False
    c.user_aliases = {}
    c.telnet_partial = b""
    return c



class FakeKeyring:
    """Korvaa keyring-kirjaston: muistinvarainen tallennus."""

    def __init__(self, raises=None):
        self.store = {}
        self.raises = raises

    def get_password(self, service, account):
        if self.raises:
            raise self.raises
        return self.store.get((service, account))

    def set_password(self, service, account, password):
        if self.raises:
            raise self.raises
        self.store[(service, account)] = password

    def delete_password(self, service, account):
        if self.raises:
            raise self.raises
        if (service, account) not in self.store:
            raise RuntimeError("ei loydy")
        del self.store[(service, account)]


class KeychainModuleTest(unittest.TestCase):
    def setUp(self):
        self._real = keychain._keyring
        self.fake = FakeKeyring()
        keychain._keyring = self.fake

    def tearDown(self):
        keychain._keyring = self._real

    def test_available_when_library_present(self):
        self.assertTrue(keychain.is_available())

    def test_not_available_without_library(self):
        keychain._keyring = None
        self.assertFalse(keychain.is_available())

    def test_get_returns_none_without_library(self):
        keychain._keyring = None
        self.assertIsNone(keychain.get_password("Ambrosia"))

    def test_set_raises_without_library(self):
        keychain._keyring = None
        with self.assertRaises(keychain.KeychainError):
            keychain.set_password("Ambrosia", "hunter2")

    def test_roundtrip(self):
        keychain.set_password("Ambrosia", "hunter2")
        self.assertEqual(keychain.get_password("Ambrosia"), "hunter2")

    def test_separate_password_per_account(self):
        keychain.set_password("Ambrosia", "eka")
        keychain.set_password("Balor", "toka")
        self.assertEqual(keychain.get_password("Ambrosia"), "eka")
        self.assertEqual(keychain.get_password("Balor"), "toka")

    def test_get_returns_none_when_backend_fails(self):
        # Lukittu avainnippu tai puuttuva backend ei saa kaataa clientia
        keychain._keyring = FakeKeyring(raises=RuntimeError("lukittu"))
        self.assertIsNone(keychain.get_password("Ambrosia"))

    def test_set_reports_backend_failure(self):
        keychain._keyring = FakeKeyring(raises=RuntimeError("lukittu"))
        with self.assertRaises(keychain.KeychainError):
            keychain.set_password("Ambrosia", "hunter2")

    def test_delete_returns_true_when_removed(self):
        keychain.set_password("Ambrosia", "hunter2")
        self.assertTrue(keychain.delete_password("Ambrosia"))
        self.assertIsNone(keychain.get_password("Ambrosia"))

    def test_delete_returns_false_when_nothing_stored(self):
        self.assertFalse(keychain.delete_password("Ambrosia"))


class ResolvePasswordTest(unittest.TestCase):
    def setUp(self):
        self._real = keychain._keyring
        keychain._keyring = FakeKeyring()
        self.c = make_client()
        self.c.username = "Ambrosia"
        self.c.env = {}

    def tearDown(self):
        keychain._keyring = self._real

    def test_prefers_keychain_over_env(self):
        self.c.env = {"BATMUD_PASS": "vanha-env-salasana"}
        keychain.set_password("Ambrosia", "avainnipun-salasana")
        self.assertEqual(self.c.resolve_password(), "avainnipun-salasana")

    def test_falls_back_to_env(self):
        self.c.env = {"BATMUD_PASS": "vanha-env-salasana"}
        self.assertEqual(self.c.resolve_password(), "vanha-env-salasana")

    def test_empty_when_neither_is_set(self):
        self.assertEqual(self.c.resolve_password(), "")

    def test_without_username_uses_env(self):
        # Ilman tunnusta avainnipusta ei voi hakea mitaan
        self.c.username = ""
        self.c.env = {"BATMUD_PASS": "env-salasana"}
        self.assertEqual(self.c.resolve_password(), "env-salasana")

class FormatDebugBytesTest(unittest.TestCase):
    def test_plain_text(self):
        self.assertEqual(format_debug_bytes(b"hi"), "hi")

    def test_iac_ga(self):
        data = bytes([batclient.IAC, batclient.GA])
        self.assertEqual(format_debug_bytes(data), "[IAC GA]")

    def test_iac_will_eor(self):
        data = bytes([batclient.IAC, batclient.WILL, batclient.TELOPT_EOR])
        self.assertEqual(format_debug_bytes(data), "[IAC WILL EOR]")

    def test_control_chars(self):
        self.assertEqual(format_debug_bytes(bytes([10])), "[LF]")
        self.assertEqual(format_debug_bytes(bytes([13])), "[CR]")
        self.assertEqual(format_debug_bytes(bytes([27])), "[ESC]")


class HandleTelnetTest(unittest.TestCase):
    def setUp(self):
        self.c = make_client()

    def test_plain_text_passthrough(self):
        text, prompt = self.c.handle_telnet(b"hello")
        self.assertEqual(text, "hello")
        self.assertFalse(prompt)

    def test_ga_marks_prompt(self):
        text, prompt = self.c.handle_telnet(bytes([batclient.IAC, batclient.GA]))
        self.assertEqual(text, "")
        self.assertTrue(prompt)

    def test_eor_marks_prompt(self):
        text, prompt = self.c.handle_telnet(bytes([batclient.IAC, batclient.EOR]))
        self.assertEqual(text, "")
        self.assertTrue(prompt)

    def test_text_then_ga(self):
        data = b"abc" + bytes([batclient.IAC, batclient.GA])
        text, prompt = self.c.handle_telnet(data)
        self.assertEqual(text, "abc")
        self.assertTrue(prompt)

    def test_escaped_iac(self):
        # IAC IAC -> yksi 0xFF tavu (ei komento)
        text, prompt = self.c.handle_telnet(bytes([batclient.IAC, batclient.IAC]))
        self.assertEqual(text, "\xff")
        self.assertFalse(prompt)

    def test_do_eor_without_writer(self):
        # Ei kaadu vaikka writer puuttuu; komento kuluu eikä jää tekstiin
        data = bytes([batclient.IAC, batclient.DO, batclient.TELOPT_EOR])
        text, prompt = self.c.handle_telnet(data)
        self.assertEqual(text, "")
        self.assertFalse(prompt)

    def test_will_echo_sets_echo_off(self):
        data = bytes([batclient.IAC, batclient.WILL, batclient.TELOPT_ECHO])
        self.c.handle_telnet(data)
        self.assertTrue(self.c.echo_off)

    def test_subnegotiation_skipped(self):
        data = bytes([batclient.IAC, batclient.SB, 1, 2, 3,
                      batclient.IAC, batclient.SE])
        text, prompt = self.c.handle_telnet(data)
        self.assertEqual(text, "")
        self.assertFalse(prompt)

    def test_split_iac_ga_across_packets(self):
        # TCP voi katkaista sekvenssin: IAC jaa edelliseen pakettiin
        text1, prompt1 = self.c.handle_telnet(b"hungry" + bytes([batclient.IAC]))
        self.assertEqual(text1, "hungry")
        self.assertFalse(prompt1)

        text2, prompt2 = self.c.handle_telnet(bytes([batclient.GA]))
        self.assertEqual(text2, "")
        self.assertTrue(prompt2)

    def test_split_iac_will_echo_across_packets(self):
        self.c.handle_telnet(b"Password:" + bytes([batclient.IAC, batclient.WILL]))
        self.c.handle_telnet(bytes([batclient.TELOPT_ECHO]))
        self.assertTrue(self.c.echo_off)

    def test_iac_will_echo_split_into_three_packets(self):
        self.c.handle_telnet(bytes([batclient.IAC]))
        self.c.handle_telnet(bytes([batclient.WILL]))
        self.c.handle_telnet(bytes([batclient.TELOPT_ECHO]))
        self.assertTrue(self.c.echo_off)

    def test_incomplete_subnegotiation_is_buffered(self):
        text1, _ = self.c.handle_telnet(b"hi" + bytes([batclient.IAC, batclient.SB, 201]))
        self.assertEqual(text1, "hi")

        text2, _ = self.c.handle_telnet(
            bytes([1, 2, 3, batclient.IAC, batclient.SE]) + b"there")
        self.assertEqual(text2, "there")

    def test_runaway_subnegotiation_does_not_swallow_output(self):
        # Paattymaton SB ei saa niella loputtomasti tulostetta
        self.c.handle_telnet(bytes([batclient.IAC, batclient.SB]) + b"x" * (batclient.TELNET_PARTIAL_MAX + 1))
        text, _ = self.c.handle_telnet(b"nakyy viela")
        self.assertEqual(text, "nakyy viela")



class FakeWriter:
    """Korvaa asyncio StreamWriterin: kerää lähetetyn datan."""

    def __init__(self):
        self.sent = []
        self.closed = False

    def write(self, data):
        self.sent.append(data)

    async def drain(self):
        pass

    def close(self):
        self.closed = True



class CloseConnectionTest(unittest.TestCase):
    def setUp(self):
        self.c = make_client()

    def test_clears_reader_and_writer(self):
        self.c.writer = FakeWriter()
        self.c.reader = object()
        self.c.close_connection()
        self.assertIsNone(self.c.reader)
        self.assertIsNone(self.c.writer)

    def test_closes_the_writer(self):
        writer = FakeWriter()
        self.c.writer = writer
        self.c.reader = object()
        self.c.close_connection()
        self.assertTrue(writer.closed)

    def test_safe_when_already_disconnected(self):
        self.c.writer = None
        self.c.reader = None
        self.c.close_connection()
        self.assertIsNone(self.c.reader)

class SendCommandTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.c = make_client()
        self.c.writer = FakeWriter()
        self.c.reader = object()
        self.c.command_history = deque(maxlen=100)
        self.c.history_index = -1

    async def test_normal_command_goes_to_history(self):
        await self.c.send_command("kill rat")
        self.assertEqual(list(self.c.command_history), ["kill rat"])

    async def test_password_never_enters_history(self):
        # Ei saa nojata echo_off:iin: auto_login tietaa itse lahettavansa salasanan
        self.c.echo_off = False
        await self.c.send_command("hunter2", is_password=True)
        self.assertEqual(list(self.c.command_history), [])

    async def test_password_is_still_sent_to_server(self):
        await self.c.send_command("hunter2", is_password=True)
        self.assertEqual(self.c.writer.sent, [b"hunter2\n"])

class SendEncodingTest(unittest.IsolatedAsyncioTestCase):
    async def test_unencodable_character_keeps_the_connection(self):
        c = make_client()
        c.command_history = deque()
        c.writer, c.reader = FakeWriter(), object()
        sent = []
        c.writer.write = sent.append
        await c.send_command("10 € ÿ")
        self.assertIsNotNone(c.writer)
        self.assertEqual(sent, [b"10 ? \xff\xff\n"])


class AutoLoginTest(unittest.IsolatedAsyncioTestCase):
    async def login(self, target, switch_after=None):
        c = make_client()
        c.env = {}
        c.username, c.password = "Ambrosia", "hunter2"
        c.current_target = target
        c.output, c.sent = [], []
        c.add_output = c.output.append

        async def send(cmd, is_password=False):
            c.sent.append(cmd)

        waits = []

        async def no_wait(_):
            waits.append(1)
            if len(waits) == switch_after:
                c.writer = object()  # Yhteys vaihtui odotuksen aikana

        c.send_command = send
        with unittest.mock.patch.object(batclient.asyncio, "sleep", no_wait):
            await c.auto_login()
        return c

    async def test_logs_in_to_own_server(self):
        c = await self.login(("BAT.org", 23))
        self.assertEqual(c.sent, ["Ambrosia", "hunter2"])

    async def test_connection_change_stops_the_login(self):
        own = ("bat.org", 23)
        self.assertEqual((await self.login(own, switch_after=1)).sent, [])
        self.assertEqual((await self.login(own, switch_after=2)).sent, ["Ambrosia"])

    async def test_other_server_gets_no_credentials(self):
        for target in (("example.org", 23), ("bat.org", 4000), None):
            c = await self.login(target)
            self.assertEqual(c.sent, [], target)
            self.assertIn("Eri palvelin", c.output[0])


class ExpandAliasTest(unittest.TestCase):
    def setUp(self):
        self.c = make_client()

    def test_no_aliases_returns_input(self):
        self.assertEqual(self.c.expand_alias("kk"), "kk")

    def test_alias_without_args(self):
        self.c.user_aliases = {"kk": "kill kobold"}
        self.assertEqual(self.c.expand_alias("kk"), "kill kobold")

    def test_alias_with_args(self):
        self.c.user_aliases = {"kk": "kill"}
        self.assertEqual(self.c.expand_alias("kk kobold"), "kill kobold")

    def test_non_alias_unchanged(self):
        self.c.user_aliases = {"kk": "kill kobold"}
        self.assertEqual(self.c.expand_alias("look"), "look")

    def test_empty_input(self):
        self.c.user_aliases = {"kk": "kill kobold"}
        self.assertEqual(self.c.expand_alias(""), "")


class StripAnsiTest(unittest.TestCase):
    def setUp(self):
        self.c = make_client()

    def test_removes_color_codes(self):
        self.assertEqual(self.c.strip_ansi("\x1b[31mhi\x1b[0m"), "hi")

    def test_plain_unchanged(self):
        self.assertEqual(self.c.strip_ansi("plain"), "plain")


class ParseAnsiTest(unittest.TestCase):
    def setUp(self):
        self.c = make_client()

    def test_plain_text_single_segment(self):
        result = self.c.parse_ansi("hello")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0][0], "hello")
        self.assertEqual(result[0][1], curses.A_NORMAL)

    def test_reset_code_stripped(self):
        result = self.c.parse_ansi("\x1b[0mhi")
        text = "".join(seg for seg, _ in result)
        self.assertEqual(text, "hi")


class StyleTest(unittest.TestCase):
    """SGR-koodien tulkinta (ansi.py)."""

    def style_of(self, codes):
        return ansi.parse_styles(f"\x1b[{codes}mx")[0][1]

    def test_bold_off_code(self):
        parts = ansi.parse_styles("\x1b[1mon\x1b[22moff")
        self.assertEqual([p[1].bold for p in parts], [True, False])

    def test_bright_and_background_colors(self):
        self.assertEqual(self.style_of("97").fg, 15)
        self.assertEqual(self.style_of("41").bg, 1)

    def test_palette_arguments_are_not_separate_codes(self):
        style = self.style_of("38;5;1")
        self.assertEqual((style.fg, style.bold), (1, False))
        self.assertEqual(self.style_of("48;5;31"),
                         ansi.DEFAULT_STYLE._replace(bg=31))

    def test_rgb_arguments_are_skipped(self):
        self.assertEqual(self.style_of("38;2;1;4;7"), ansi.DEFAULT_STYLE)

    def test_truncated_palette_code_is_safe(self):
        self.assertEqual(self.style_of("38;5"), ansi.DEFAULT_STYLE)

    def test_oversized_code_is_ignored(self):
        self.assertEqual(self.style_of("9" * 5000), ansi.DEFAULT_STYLE)
        self.assertEqual(self.style_of("38;5;" + "9" * 5000), ansi.DEFAULT_STYLE)

    def test_cleaning_cannot_assemble_a_new_escape(self):
        for text in ("\x1b\x1b[K[2JA", "\x1b\x1b\x1b[K[K[KA", "\x1b\x1b[K[1mA"):
            cleaned = ansi.clean_escapes(text)
            self.assertEqual(ansi.clean_escapes(cleaned), cleaned)
            self.assertNotIn("\x1b", ansi.SGR_RE.sub("", cleaned))

    def test_style_roundtrip(self):
        style = ansi.Style(208, 4, True, True, True)
        self.assertEqual(ansi.parse_styles(ansi.style_to_sgr(style) + "x"),
                         [("x", style)])

    def test_clean_escapes_keeps_only_colors(self):
        self.assertEqual(ansi.clean_escapes("\x1b[2J\x1b[1mA\x1b[K\x1b"), "\x1b[1mA")


class StyleAttrTest(unittest.TestCase):
    """Valkoisen korostuksen on erotuttava muustakin kuin lihavoinnista."""

    def setUp(self):
        self.c = make_client()
        self.c.colors = 256
        # (fg, bg) näkyviin attribuutin sijaan
        self.pairs = []
        self.c.pair_attr = lambda fg, bg: self.pairs.append((fg, bg)) or 0

    def attr(self, codes):
        self.pairs.clear()
        attr = self.c.parse_ansi(f"\x1b[{codes}mx")[0][1]
        return self.pairs[0], attr

    def test_all_white_highlights_get_the_marker(self):
        for codes in ("1", "1;37", "97"):
            pair, attr = self.attr(codes)
            self.assertEqual(pair, (15, batclient.HIGHLIGHT_BG), codes)
            self.assertTrue(attr & curses.A_BOLD)

    def test_normal_white_is_untouched(self):
        self.assertEqual(self.attr("37"), ((7, -1), curses.A_NORMAL))

    def test_bold_color_becomes_bright(self):
        self.assertEqual(self.attr("1;31")[0], (9, -1))

    def test_explicit_background_is_kept(self):
        self.assertEqual(self.attr("1;37;41")[0], (15, 1))

    def test_modes(self):
        expected = {"bright": (15, -1), "yellow": (batclient.HIGHLIGHT_YELLOW, -1),
                    "underline": (15, -1), "off": (7, -1)}
        for mode, pair in expected.items():
            self.assertTrue(self.c.set_highlight(mode))
            got, attr = self.attr("1;37")
            self.assertEqual(got, pair, mode)
            self.assertEqual(bool(attr & curses.A_UNDERLINE), mode == "underline")

    def test_unknown_mode_keeps_current(self):
        self.assertFalse(self.c.set_highlight("nope"))
        self.assertEqual(self.c.highlight, "background")

    def test_eight_color_terminal_uses_bold(self):
        self.c.colors = 8
        self.assertEqual(self.attr("97"), ((7, -1), curses.A_BOLD))
        self.assertEqual(self.attr("38;5;208")[0], (-1, -1))


class EnvValueTest(unittest.TestCase):
    def test_hash_inside_value_is_kept(self):
        self.assertEqual(batclient.parse_env_value("abc#123"), "abc#123")

    def test_inline_comment_is_removed(self):
        self.assertEqual(batclient.parse_env_value("true   # note"), "true")
        self.assertEqual(batclient.parse_env_value("  # note"), "")

    def test_quotes_protect_the_value(self):
        self.assertEqual(batclient.parse_env_value('"a #b" # note'), "a #b")


class SessionStateTest(unittest.TestCase):
    def test_new_session_forgets_the_old_one(self):
        c = make_client()
        c.refresh_input = lambda: None
        c.echo_off = True
        c.input_capture = None
        c.input_buffer, c.cursor_pos = "hunt", 4
        c.partial_line = "half"
        c.telnet_partial = b"\xff"
        c.server_style = ansi.Style(1, -1, True, False, False)
        c.begin_session("example.org", 4000)
        self.assertEqual(c.current_target, ("example.org", 4000))
        self.assertEqual((c.input_buffer, c.cursor_pos), ("", 0))
        self.assertEqual((c.echo_off, c.partial_line, c.telnet_partial, c.server_style),
                         (False, "", b"", ansi.DEFAULT_STYLE))


class ResolveHostPortTest(unittest.TestCase):
    def setUp(self):
        self.c = make_client()
        self.c.env = {}

    def test_defaults_when_env_empty(self):
        self.assertEqual(self.c.resolve_host_port(), (batclient.HOST, batclient.PORT))

    def test_uses_env_values(self):
        self.c.env = {"BATMUD_HOST": "example.org", "BATMUD_PORT": "2000"}
        self.assertEqual(self.c.resolve_host_port(), ("example.org", 2000))

    def test_invalid_port_falls_back(self):
        self.c.env = {"BATMUD_HOST": "example.org", "BATMUD_PORT": "abc"}
        host, port = self.c.resolve_host_port()
        self.assertEqual(host, "example.org")
        self.assertEqual(port, batclient.PORT)


class ThemeDataTest(unittest.TestCase):
    def test_default_theme_exists(self):
        self.assertIn("default", THEMES)

    def test_every_theme_has_8_valid_colors(self):
        for name, theme in THEMES.items():
            colors = theme.get("colors")
            self.assertIsNotNone(colors, name)
            self.assertEqual(len(colors), 8, name)
            for rgb in colors:
                self.assertEqual(len(rgb), 3, name)
                for v in rgb:
                    self.assertTrue(0 <= v <= 255, f"{name}: {v}")

    def test_to_curses_rgb_scaling(self):
        self.assertEqual(_to_curses_rgb(0), 0)
        self.assertEqual(_to_curses_rgb(255), 1000)
        self.assertTrue(0 <= _to_curses_rgb(128) <= 1000)


class WrapSegmentsTest(unittest.TestCase):
    def setUp(self):
        self.c = make_client()

    def test_short_line_stays_one_row(self):
        rows = self.c.wrap_segments([("hello", 0)], 20)
        self.assertEqual(rows, [[("hello", 0)]])

    def test_empty_segments_produce_one_empty_row(self):
        # Tyhja rivi ei saa kadota naytolta
        self.assertEqual(self.c.wrap_segments([], 20), [[]])

    def test_exact_width_stays_one_row(self):
        rows = self.c.wrap_segments([("abcd", 0)], 4)
        self.assertEqual(rows, [[("abcd", 0)]])

    def test_breaks_at_word_boundary(self):
        rows = self.c.wrap_segments([("aaa bbb ccc", 0)], 7)
        self.assertEqual(rows, [[("aaa bbb", 0)], [("ccc", 0)]])

    def test_break_drops_the_space_at_wrap_point(self):
        rows = self.c.wrap_segments([("hello world", 0)], 8)
        self.assertEqual(rows, [[("hello", 0)], [("world", 0)]])

    def test_long_word_is_hard_broken(self):
        rows = self.c.wrap_segments([("abcdefghij", 0)], 4)
        self.assertEqual(rows, [[("abcd", 0)], [("efgh", 0)], [("ij", 0)]])

    def test_attribute_survives_continuation_rows(self):
        rows = self.c.wrap_segments([("abcdefghij", curses.A_BOLD)], 4)
        for row in rows:
            for _text, attr in row:
                self.assertEqual(attr, curses.A_BOLD)

    def test_break_between_segments_keeps_both_attributes(self):
        segments = [("hello ", curses.A_BOLD), ("world", curses.A_UNDERLINE)]
        rows = self.c.wrap_segments(segments, 8)
        self.assertEqual(
            rows,
            [[("hello", curses.A_BOLD)], [("world", curses.A_UNDERLINE)]],
        )

    def test_tab_is_expanded_to_the_next_tab_stop(self):
        rows = self.c.wrap_segments([("ab\tcd", 0)], 20)
        self.assertEqual(rows, [[("ab      cd", 0)]])

    def test_tabs_count_toward_the_width(self):
        # Sarkaimet levittyvat ruudulla, joten ne on laskettava mukaan
        rows = self.c.wrap_segments([("ab\tcd\tef\tgh", 0)], 12)
        self.assertGreater(len(rows), 1)
        for row in rows:
            self.assertLessEqual(sum(len(t) for t, _a in row), 12)

    def test_no_row_exceeds_width(self):
        text = "The quick brown fox jumps over the lazy dog again and again"
        rows = self.c.wrap_segments([(text, 0)], 12)
        for row in rows:
            self.assertLessEqual(sum(len(t) for t, _a in row), 12)


class CountingLines:
    """Rivipuskuri joka laskee montako riviä siitä oikeasti luettiin."""

    def __init__(self, lines):
        self._lines = list(lines)
        self.consumed = 0

    def __len__(self):
        return len(self._lines)

    def __reversed__(self):
        for line in reversed(self._lines):
            self.consumed += 1
            yield line


class BuildDisplayRowsTest(unittest.TestCase):
    def setUp(self):
        self.c = make_client()

    def test_short_lines_give_one_row_each(self):
        self.c.output_lines = deque(["aa", "bb", "cc"])
        rows = self.c.build_display_rows(20)
        self.assertEqual(len(rows), 3)

    def test_long_line_expands_to_several_rows(self):
        self.c.output_lines = deque(["aaa bbb ccc"])
        rows = self.c.build_display_rows(7)
        self.assertEqual(len(rows), 2)

    def test_max_rows_keeps_the_newest_rows(self):
        self.c.output_lines = deque(["old", "new"])
        rows = self.c.build_display_rows(20, max_rows=1)
        self.assertEqual(rows, [[("new", 0)]])

    def test_only_reads_as_many_lines_as_max_rows_needs(self):
        # PgUp nojaa tahan: vierityksen hinta on suhteessa vierityssyvyyteen,
        # ei puskurin kokoon (10 000 rivin lapikaynti nakyisi viiveena)
        lines = CountingLines(["rivi %d" % i for i in range(1000)])
        self.c.output_lines = lines
        rows = self.c.build_display_rows(20, max_rows=3)
        self.assertEqual(len(rows), 3)
        self.assertLessEqual(lines.consumed, 4)

    def test_ansi_codes_are_not_counted_as_width(self):
        # Varilliset koodit vaatisivat initscr():n, joten kaytetaan bold-koodia
        self.c.output_lines = deque(["\x1b[1mabcd\x1b[0m"])
        rows = self.c.build_display_rows(4)
        self.assertEqual(len(rows), 1)



def make_screen_client():
    """BatClient jolla on valeikkunat, jotta tulostuslogiikkaa voi ajaa."""
    c = make_client()
    c.height, c.width = 12, 46
    c.scroll_offset = 0
    c.output_lines = deque(maxlen=10000)
    c.partial_line = ""
    c.mud_prompt = ""
    c.input_buffer = ""
    c.cursor_pos = 0
    c.log_file = None
    c.unseen_rows = 0
    c.input_capture = None
    c.input_hidden = False
    c.input_prompt = None
    c.output_win = FakeWindow()
    c.input_win = FakeWindow()
    return c


class ProcessServerTextTest(unittest.TestCase):
    def setUp(self):
        self.c = make_screen_client()

    def test_complete_lines_are_printed(self):
        self.c.process_server_text("eka\ntoka\n", False)
        self.assertEqual(list(self.c.output_lines), ["eka", "toka"])
        self.assertEqual(self.c.partial_line, "")

    def test_incomplete_line_is_held_not_printed(self):
        # Tama on se vika: kesken jaanytta rivia ei saa tulostaa omana rivinaan
        self.c.process_server_text("Welcome to BatMUD! Please enter your ", False)
        self.assertEqual(list(self.c.output_lines), [])
        self.assertEqual(self.c.partial_line, "Welcome to BatMUD! Please enter your ")

    def test_held_line_joins_the_next_packet(self):
        self.c.process_server_text("Welcome to BatMUD! Please enter your ", False)
        self.c.process_server_text("name at the prompt below.\n", False)
        self.assertEqual(
            list(self.c.output_lines),
            ["Welcome to BatMUD! Please enter your name at the prompt below."])

    def test_prompt_goes_to_input_line_not_output(self):
        self.c.process_server_text("hp:100 sp:50 > ", True)
        self.assertEqual(self.c.mud_prompt, "hp:100 sp:50 > ")
        self.assertEqual(list(self.c.output_lines), [])

    def test_line_before_prompt_is_printed(self):
        self.c.process_server_text("You are hungry.\nhp:100 sp:50 > ", True)
        self.assertEqual(list(self.c.output_lines), ["You are hungry."])
        self.assertEqual(self.c.mud_prompt, "hp:100 sp:50 > ")

    def test_held_line_completes_into_a_prompt(self):
        # Rivi katkeaa pakettirajalle ja IAC GA tulee vasta seuraavassa
        self.c.process_server_text("hp:100 ", False)
        self.c.process_server_text("sp:50 > ", True)
        self.assertEqual(self.c.mud_prompt, "hp:100 sp:50 > ")
        self.assertEqual(list(self.c.output_lines), [])


class ColorCarryTest(unittest.TestCase):
    def test_color_continues_on_the_next_line(self):
        text, style = ansi.carry_style("\x1b[1;32ma\nb\x1b[0m\nc\n", ansi.DEFAULT_STYLE)
        styles = [ansi.parse_styles(line)[0][1] for line in text.split("\n")[:3]]
        self.assertEqual([(st.fg, st.bold) for st in styles],
                         [(2, True), (2, True), (-1, False)])
        self.assertEqual(style, ansi.DEFAULT_STYLE)


class CountDisplayRowsTest(unittest.TestCase):
    def setUp(self):
        self.c = make_screen_client()  # width 46 -> rivitys 45 sarakkeeseen

    def test_short_lines_count_one_each(self):
        self.assertEqual(self.c.count_display_rows(["aa", "bb", "cc"]), 3)

    def test_empty_line_still_counts_one(self):
        self.assertEqual(self.c.count_display_rows([""]), 1)

    def test_wrapped_line_counts_all_its_rows(self):
        # 100 merkkia 45 sarakkeeseen -> 45 + 45 + 10 = 3 rivia
        self.assertEqual(self.c.count_display_rows(["x" * 100]), 3)


class ScrollFreezeTest(unittest.TestCase):
    def setUp(self):
        self.c = make_screen_client()  # korkeus 12 -> output 10 rivia
        for i in range(1, 31):
            self.c.output_lines.append("rivi %02d" % i)

    def test_view_stays_put_when_scrolled_back(self):
        self.c.scroll_offset = 5
        self.c.refresh_output()
        before = self.c.output_win.drawn()

        self.c.add_output("UUSI viesti mudista\n")

        self.assertEqual(self.c.output_win.drawn(), before)

    def test_scroll_offset_grows_by_the_added_rows(self):
        self.c.scroll_offset = 5
        self.c.add_output("eka\ntoka\n")
        self.assertEqual(self.c.scroll_offset, 7)
        self.assertEqual(self.c.unseen_rows, 2)

    def test_counts_display_rows_not_logical_lines(self):
        self.c.scroll_offset = 5
        self.c.add_output("x" * 100 + "\n")  # yksi looginen rivi, 3 naytorivia
        self.assertEqual(self.c.unseen_rows, 3)
        self.assertEqual(self.c.scroll_offset, 8)

    def test_nothing_changes_at_the_bottom(self):
        self.c.scroll_offset = 0
        self.c.add_output("uusi\n")
        self.assertEqual(self.c.scroll_offset, 0)
        self.assertEqual(self.c.unseen_rows, 0)

    def test_bottom_view_still_follows_new_output(self):
        self.c.scroll_offset = 0
        self.c.add_output("VIIMEISIN\n")
        self.assertEqual(self.c.output_win.drawn()[-1], "VIIMEISIN")

    def test_unseen_clears_when_returning_to_the_bottom(self):
        self.c.scroll_offset = 5
        self.c.add_output("uusi\n")
        self.assertEqual(self.c.unseen_rows, 1)

        self.c.scroll_offset = 0  # kuten End tai Enter
        self.c.refresh_output()
        self.assertEqual(self.c.unseen_rows, 0)


class InputCaptureTest(unittest.IsolatedAsyncioTestCase):
    """Seuraavan syoterivin ohjaus komennolle palvelimen sijaan."""

    def setUp(self):
        self.c = make_screen_client()
        self.got = []

        async def callback(value):
            self.got.append(value)

        self.callback = callback

    def test_request_input_sets_prompt_and_hides(self):
        self.c.request_input("Salasana: ", self.callback, hidden=True)
        self.assertEqual(self.c.input_prompt, "Salasana: ")
        self.assertTrue(self.c.input_hidden)

    def test_request_input_clears_half_typed_buffer(self):
        self.c.input_buffer = "puoliksi kirjoitettu"
        self.c.cursor_pos = 8
        self.c.request_input("Salasana: ", self.callback)
        self.assertEqual(self.c.input_buffer, "")
        self.assertEqual(self.c.cursor_pos, 0)

    async def test_deliver_passes_typed_text_to_callback(self):
        self.c.request_input("Salasana: ", self.callback, hidden=True)
        self.c.input_buffer = "hunter2"
        await self.c.deliver_captured_input()
        self.assertEqual(self.got, ["hunter2"])

    async def test_deliver_clears_capture_state(self):
        self.c.request_input("Salasana: ", self.callback, hidden=True)
        self.c.input_buffer = "hunter2"
        await self.c.deliver_captured_input()
        self.assertIsNone(self.c.input_capture)
        self.assertFalse(self.c.input_hidden)
        self.assertIsNone(self.c.input_prompt)
        self.assertEqual(self.c.input_buffer, "")

    async def test_password_never_reaches_command_history(self):
        self.c.command_history = deque(maxlen=100)
        self.c.request_input("Salasana: ", self.callback, hidden=True)
        self.c.input_buffer = "hunter2"
        await self.c.deliver_captured_input()
        self.assertEqual(list(self.c.command_history), [])

    def test_hidden_input_is_not_drawn_on_screen(self):
        self.c.request_input("Salasana: ", self.callback, hidden=True)
        self.c.input_buffer = "hunter2"
        self.c.refresh_input()
        drawn = " ".join(self.c.input_win.drawn())
        self.assertIn("Salasana:", drawn)
        self.assertNotIn("hunter2", drawn)

    def test_capture_prompt_replaces_mud_prompt(self):
        self.c.mud_prompt = "hp:100 sp:50 > "
        self.c.request_input("Salasana: ", self.callback)
        self.c.refresh_input()
        drawn = " ".join(self.c.input_win.drawn())
        self.assertIn("Salasana:", drawn)
        self.assertNotIn("hp:100", drawn)


class KeychainCommandTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from cmds.keychain import KeychainCommand
        self._real = keychain._keyring
        keychain._keyring = FakeKeyring()
        self.c = make_screen_client()
        self.c.username = "Ambrosia"
        self.c.env = {}
        self.c.password = ""
        self.cmd = KeychainCommand(self.c)

    def tearDown(self):
        keychain._keyring = self._real

    def printed(self):
        return "\n".join(self.c.output_lines)

    async def test_set_asks_for_password_hidden(self):
        await self.cmd.execute("set")
        self.assertIsNotNone(self.c.input_capture)
        self.assertTrue(self.c.input_hidden)

    async def test_set_stores_the_typed_password(self):
        await self.cmd.execute("set")
        self.c.input_buffer = "hunter2"
        await self.c.deliver_captured_input()
        self.assertEqual(keychain.get_password("Ambrosia"), "hunter2")

    async def test_set_takes_effect_without_restart(self):
        await self.cmd.execute("set")
        self.c.input_buffer = "hunter2"
        await self.c.deliver_captured_input()
        self.assertEqual(self.c.password, "hunter2")

    async def test_empty_input_stores_nothing(self):
        await self.cmd.execute("set")
        self.c.input_buffer = ""
        await self.c.deliver_captured_input()
        self.assertIsNone(keychain.get_password("Ambrosia"))

    async def test_password_is_never_echoed_to_output(self):
        await self.cmd.execute("set")
        self.c.input_buffer = "hunter2"
        await self.c.deliver_captured_input()
        self.assertNotIn("hunter2", self.printed())

    async def test_status_does_not_reveal_the_password(self):
        keychain.set_password("Ambrosia", "hunter2")
        await self.cmd.execute("")
        self.assertNotIn("hunter2", self.printed())

    async def test_status_reports_when_stored(self):
        keychain.set_password("Ambrosia", "hunter2")
        await self.cmd.execute("")
        self.assertIn("Ambrosia", self.printed())

    async def test_remove_deletes_stored_password(self):
        keychain.set_password("Ambrosia", "hunter2")
        await self.cmd.execute("remove")
        self.assertIsNone(keychain.get_password("Ambrosia"))

    async def test_remove_falls_back_to_env_password(self):
        keychain.set_password("Ambrosia", "hunter2")
        self.c.env = {"BATMUD_PASS": "env-salasana"}
        await self.cmd.execute("remove")
        self.assertEqual(self.c.password, "env-salasana")

    async def test_reports_when_keyring_is_missing(self):
        keychain._keyring = None
        await self.cmd.execute("set")
        self.assertIn("keyring", self.printed())
        self.assertIsNone(self.c.input_capture)

class MaxScrollOffsetTest(unittest.TestCase):
    def setUp(self):
        self.c = make_client()
        self.c.height = 5  # output-ikkuna on 3 rivia korkea
        self.c.width = 6   # wrapataan 5 sarakkeeseen

    def test_zero_when_everything_fits(self):
        self.c.output_lines = deque(["aa", "bb"])
        self.assertEqual(self.c.max_scroll_offset(), 0)

    def test_counts_wrapped_rows_not_logical_lines(self):
        # Yksi looginen rivi joka wrappautuu neljalle naytoriville
        self.c.output_lines = deque(["aaaa bbbb cccc dddd"])  # 4 x 4 merkkia
        self.assertEqual(self.c.max_scroll_offset(), 1)

class FakeWindow:
    """Minimaalinen curses-ikkunan korvike: kerää mitä ruudulle piirrettiin."""

    def __init__(self):
        self.cells = {}

    def erase(self):
        self.cells = {}

    def addstr(self, y, x, text, attr=0):
        self.cells.setdefault(y, []).append((x, text))

    def noutrefresh(self):
        pass

    def move(self, y, x):
        pass

    def touchwin(self):
        pass

    def refresh(self):
        pass

    def drawn(self):
        """Piirretyt rivit ylhäältä alas merkkijonoina"""
        return [
            "".join(t for _x, t in sorted(self.cells[y]))
            for y in sorted(self.cells)
        ]


class RefreshOutputTest(unittest.TestCase):
    def setUp(self):
        self.c = make_client()
        self.c.height = 5  # output-ikkuna 3 riviä
        self.c.width = 8   # wrapataan 7 sarakkeeseen
        self.c.scroll_offset = 0
        self.c.output_win = FakeWindow()

    def test_long_line_is_wrapped_not_truncated(self):
        self.c.output_lines = deque(["aaa bbb ccc"])
        self.c.refresh_output()
        self.assertEqual(self.c.output_win.drawn(), ["aaa bbb", "ccc"])

    def test_only_the_newest_rows_fit_on_screen(self):
        self.c.output_lines = deque(["aa", "bb", "cc", "dd"])
        self.c.refresh_output()
        self.assertEqual(self.c.output_win.drawn(), ["bb", "cc", "dd"])

    def test_scroll_offset_shows_older_rows(self):
        self.c.output_lines = deque(["aa", "bb", "cc", "dd"])
        self.c.scroll_offset = 1
        self.c.refresh_output()
        self.assertEqual(self.c.output_win.drawn(), ["aa", "bb", "cc"])

    def test_scroll_offset_is_clamped_to_available_rows(self):
        self.c.output_lines = deque(["aa", "bb"])
        self.c.scroll_offset = 10
        self.c.refresh_output()
        self.assertEqual(self.c.scroll_offset, 0)
        self.assertEqual(self.c.output_win.drawn(), ["aa", "bb"])


if __name__ == "__main__":
    unittest.main()
