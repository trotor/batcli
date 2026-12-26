"""
ANSI-värikoodien (SGR) tulkinta ilman cursesia.

Style kuvaa tekstin tyylin sellaisena kuin palvelin sen pyysi. Päätteen
värimäärä ja korostustapa ratkaistaan vasta BatClient.style_attr():ssa.
"""

import re
from collections import namedtuple

# fg/bg: -1 = päätteen oletus, 0-7 perusvärit, 8-15 kirkkaat, 16-255 paletti
Style = namedtuple("Style", "fg bg bold underline reverse")
DEFAULT_STYLE = Style(-1, -1, False, False, False)

SGR_RE = re.compile(r'\x1b\[([0-9;]*)m')

# Muut ohjaussekvenssit (kursorin siirto, ruudun tyhjennys) ja irralliset
# ESC-merkit näkyisivät curses-ikkunassa roskana
_OTHER_CSI_RE = re.compile(r'\x1b\[[0-9;:<=>?]*[ -/]*[@-ln-~]')
_STRAY_ESC_RE = re.compile(r'\x1b(?!\[[0-9;]*m)')


def clean_escapes(text):
    """Poista kaikki muut ohjaussekvenssit paitsi värikoodit."""
    # Poisto voi liittää palat uudeksi sekvenssiksi, joten toista kunnes
    # mikään ei muutu
    while True:
        cleaned = _STRAY_ESC_RE.sub('', _OTHER_CSI_RE.sub('', text))
        if cleaned == text:
            return cleaned
        text = cleaned


def apply_sgr(style, params):
    """Palauta tyyli, joka on voimassa koodin ESC[<params>m jälkeen."""
    # Yli kolminumeroinen koodi ei ole kelvollinen: -1 ohitetaan. int() myös
    # kaatuisi tuhansien numeroiden pituiseen arvoon.
    codes = [(int(p) if len(p) <= 3 else -1) if p else 0
             for p in params.split(';')]
    i = 0
    while i < len(codes):
        code = codes[i]
        i += 1
        if code == 0:
            style = DEFAULT_STYLE
        elif code == 1:
            style = style._replace(bold=True)
        elif code == 22:
            style = style._replace(bold=False)
        elif code in (4, 24):
            style = style._replace(underline=code == 4)
        elif code in (7, 27):
            style = style._replace(reverse=code == 7)
        elif 30 <= code <= 37:
            style = style._replace(fg=code - 30)
        elif 90 <= code <= 97:
            style = style._replace(fg=code - 90 + 8)
        elif code == 39:
            style = style._replace(fg=-1)
        elif 40 <= code <= 47:
            style = style._replace(bg=code - 40)
        elif 100 <= code <= 107:
            style = style._replace(bg=code - 100 + 8)
        elif code == 49:
            style = style._replace(bg=-1)
        elif code in (38, 48):
            # 38;5;n = paletin väri, 38;2;r;g;b = RGB. Argumentit on
            # ohitettava yhtenä pakettina, muuten 38;5;1 sytyttäisi lihavoinnin.
            mode = codes[i] if i < len(codes) else None
            if mode == 5:
                if i + 1 < len(codes) and 0 <= codes[i + 1] <= 255:
                    field = 'fg' if code == 38 else 'bg'
                    style = style._replace(**{field: codes[i + 1]})
                i += 2
            elif mode == 2:
                i += 4  # RGB-värejä ei tueta, säilytetään nykyinen
    return style


def style_to_sgr(style):
    """Koodi, joka tuottaa tyylin oletustilasta (tyhjä oletustyylille)."""
    codes = []
    if style.bold:
        codes.append('1')
    if style.underline:
        codes.append('4')
    if style.reverse:
        codes.append('7')
    if style.fg >= 0:
        codes.append(f'38;5;{style.fg}')
    if style.bg >= 0:
        codes.append(f'48;5;{style.bg}')
    return f"\x1b[{';'.join(codes)}m" if codes else ''


def parse_styles(text):
    """Jaa teksti (teksti, Style) -paloiksi."""
    result = []
    style = DEFAULT_STYLE
    pos = 0
    for match in SGR_RE.finditer(text):
        if match.start() > pos:
            result.append((text[pos:match.start()], style))
        style = apply_sgr(style, match.group(1))
        pos = match.end()
    if pos < len(text):
        result.append((text[pos:], style))
    return result


def carry_style(text, style):
    """Jatka rivinvaihdon yli auki jäänyttä väriä.

    Rivit tallennetaan ja tulkitaan yksitellen, joten jokaisen rivin alkuun
    lisätään siinä kohdassa voimassa oleva tyyli.

    Returns:
        (teksti, tyyli tekstin lopussa)
    """
    lines = text.split('\n')
    for n, line in enumerate(lines):
        if line:
            lines[n] = style_to_sgr(style) + line
        for match in SGR_RE.finditer(line):
            style = apply_sgr(style, match.group(1))
    return '\n'.join(lines), style
