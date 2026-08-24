"""
/keychain - Salasanan tallennus käyttöjärjestelmän avainnippuun
"""

import keychain
from cmds.base import Command


class KeychainCommand(Command):
    name = "keychain"
    aliases = ["kc"]
    description = "Tallenna salasana avainnippuun (.env:n sijaan)"
    usage = "/keychain [set|remove]"

    async def execute(self, args):
        action = args.strip().lower()

        if action in ("", "status"):
            self.show_status()
        elif action == "set":
            await self.ask_password()
        elif action == "remove":
            self.remove_password()
        else:
            self.show_usage()

        return True

    # === Toiminnot ===

    def show_status(self):
        """Kerro onko salasana tallessa - ei koskaan näytä itse salasanaa."""
        if not keychain.is_available():
            self.info(
                "Avainnippu ei ole käytettävissä: keyring-kirjastoa ei ole "
                "asennettu. Asenna: pip install -r requirements.txt"
            )
            return

        if not self.client.username:
            self.info("BATMUD_USER puuttuu .env-tiedostosta")
            return

        user = self.client.username
        if keychain.get_password(user):
            self.info(f"Salasana on tallessa avainnipussa tunnukselle {user}")
        elif self.client.env.get('BATMUD_PASS'):
            self.info(
                f"Ei salasanaa avainnipussa tunnukselle {user} - käytössä on "
                ".env:n BATMUD_PASS. Tallenna turvallisemmin: /keychain set"
            )
        else:
            self.info(f"Ei tallennettua salasanaa tunnukselle {user}")

    async def ask_password(self):
        """Kysy salasana piilotettuna ja tallenna se."""
        if not keychain.is_available():
            self.error(
                "keyring-kirjastoa ei ole asennettu "
                "(pip install -r requirements.txt)"
            )
            return

        if not self.client.username:
            self.error("Aseta ensin BATMUD_USER .env-tiedostoon")
            return

        self.client.request_input(
            f"Salasana ({self.client.username}): ",
            self.store_password,
            hidden=True,
        )

    async def store_password(self, password):
        """Tallenna kirjoitettu salasana. Kutsutaan syötteen valmistuttua."""
        if not password:
            self.info("Peruttu - salasanaa ei tallennettu")
            return

        try:
            keychain.set_password(self.client.username, password)
        except keychain.KeychainError as e:
            self.error(f"Tallennus epäonnistui: {e}")
            return

        # Ota käyttöön heti, jotta /connect toimii ilman uudelleenkäynnistystä
        self.client.password = password
        self.info(f"Salasana tallennettu avainnippuun ({self.client.username})")

        if self.client.env.get('BATMUD_PASS'):
            self.info(
                "Voit nyt poistaa BATMUD_PASS-rivin .env-tiedostosta"
            )

    def remove_password(self):
        """Poista salasana avainnipusta."""
        if not self.client.username:
            self.error("BATMUD_USER puuttuu .env-tiedostosta")
            return

        if keychain.delete_password(self.client.username):
            self.info(f"Salasana poistettu avainnipusta ({self.client.username})")
        else:
            self.info("Avainnipussa ei ollut salasanaa")

        # Palaa .env:n salasanaan jos sellainen on
        self.client.password = self.client.resolve_password()
