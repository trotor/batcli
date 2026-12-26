"""
/highlight - Valitse miten korostettu valkoinen teksti näytetään
"""

from cmds.base import Command


class HighlightCommand(Command):
    name = "highlight"
    aliases = ["hl", "korostus"]
    description = "Valitse valkoisen korostuksen tapa"
    usage = "/highlight [background|bright|yellow|underline|off]"

    async def execute(self, args):
        """Näytä tai vaihda korostustapa."""
        mode = args.strip().lower()
        if mode and not self.client.set_highlight(mode):
            self.error(f"Tuntematon korostustapa: {mode}")
            self.show_usage()
            return True

        self.info(f"Valkoisen korostus: {self.client.highlight}")
        self.output("  Näyte: tavallinen \x1b[37mvalkoinen\x1b[0m "
                    "\x1b[1;37mkorostettu\x1b[0m tavallinen\n")
        if self.client.colors < 16:
            self.output("  Pääte näyttää alle 16 väriä, joten korostus on "
                        "pelkkä lihavointi\n")
        if not mode:
            self.show_usage()
        self.output(f"  Pysyväksi: HIGHLIGHT={self.client.highlight} "
                    ".env-tiedostoon\n")
        return True
