"""
Salasanan tallennus käyttöjärjestelmän avainnippuun.

Käyttää keyring-kirjastoa, joka osaa macOS Keychainin, Linuxin Secret
Servicen ja Windowsin Credential Locker -palvelun. Kirjasto on
valinnainen: jos sitä ei ole asennettu, kaikki toiminnot kertovat siitä
siististi eikä client kaadu. Näin git pull ilman pip installia ei riko
olemassa olevaa asennusta.
"""

# Palvelun nimi avainnipussa; tili on BatMUD-käyttäjätunnus
SERVICE = "batcli"

try:
    import keyring as _keyring
except ImportError:  # pragma: no cover - riippuu asennuksesta
    _keyring = None


class KeychainError(Exception):
    """Avainnippua ei voitu käyttää."""


def is_available():
    """Onko avainnippu käytettävissä (keyring asennettu)."""
    return _keyring is not None


def get_password(account):
    """Hae salasana avainnipusta.

    Args:
        account: BatMUD-käyttäjätunnus

    Returns:
        Salasana, tai None jos sitä ei löydy tai avainnippua ei voi lukea.
        Lukeminen ei koskaan nosta poikkeusta - lukittu avainnippu tai
        puuttuva backend ei saa estää clientin käynnistymistä.
    """
    if _keyring is None or not account:
        return None
    try:
        return _keyring.get_password(SERVICE, account)
    except Exception:
        return None


def set_password(account, password):
    """Tallenna salasana avainnippuun.

    Raises:
        KeychainError: jos avainnippua ei ole käytettävissä tai
            tallennus epäonnistui.
    """
    if _keyring is None:
        raise KeychainError(
            "keyring-kirjastoa ei ole asennettu (pip install -r requirements.txt)"
        )
    if not account:
        raise KeychainError("BATMUD_USER puuttuu .env-tiedostosta")
    try:
        _keyring.set_password(SERVICE, account, password)
    except Exception as e:
        raise KeychainError(str(e))


def delete_password(account):
    """Poista salasana avainnipusta.

    Returns:
        True jos salasana poistettiin, False jos sitä ei ollut.
    """
    if _keyring is None or not account:
        return False
    try:
        _keyring.delete_password(SERVICE, account)
        return True
    except Exception:
        return False
