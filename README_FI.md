# BatCLI

Yksinkertainen terminaalipohjainen MUD-client [BatMUD](https://www.bat.org)-peliin (bat.org:23).

![BatCLI kuvakaappaus](assets/screenshot.png)

## Ominaisuudet

- Telnet-yhteys BatMUD:iin
- ANSI-värituki
- ISO-8859-1 merkistökoodaus (pohjoismaiset merkit)
- Unicode-syöttötuki
- Komentohistoria (Ctrl-P / Ctrl-N)
- Rivin muokkaus kursorilla
- Vieritys taaksepäin tulostushistoriassa
- **Rivitys**: Pitkät rivit rivitetään ruudun leveyteen sanarajoilta, mitään ei jää näkymättömiin
- **Vakaa vieritys**: Kun luet vanhempaa tekstiä, uusi tuloste ei työnnä näkymää; statusrivi kertoo montako riviä on lukematta
- **Salasana avainnipussa**: Tallenna salasana käyttöjärjestelmän avainnippuun `/keychain set` -komennolla selkokielisen `.env`:n sijaan
- Automaattinen kirjautuminen .env-tiedostosta
- **Prompt hold**: MUD:n prompt (IAC GA/EOR) näkyy syöttörivillä
- **Salasanan piilotus**: Syöte piilotetaan kun palvelin pyytää salasanaa
- **Yhteydenhallinta**: Selkeät ilmoitukset yhteyden katketessa tai virhetilanteissa
- **Debug-tila**: Näytä raaka telnet-data komennolla `/debug on`
- **Sessioiden tallennus**: Tallenna sessiot tiedostoon `/log`-komennolla
- **Automaattinen loggaus**: Aloita loggaus automaattisesti .env:stä
- **Käyttäjäaliakset**: Luo pikakomentoja `/alias`-komennolla
- **Valkoinen korostus**: Korostettu valkoinen teksti saa oman taustan, jotta se erottuu tavallisesta tekstistä. Tavan voi vaihtaa `/highlight`-komennolla
- **Väriteemat**: Vaihda väripaletti `/theme`-komennolla (default, matrix, amber, solarized)
- **Automaattinen uudelleenyhdistys**: Yhdistää itsestään takaisin (kasvavalla viiveellä) jos yhteys katkeaa yllättäen (poista käytöstä `AUTO_RECONNECT=false`)

## Vaatimukset

- Python 3.7+
- Ei ulkoisia riippuvuuksia (käyttää vain standardikirjastoa)

## Asennus

```bash
git clone https://github.com/trotor/batcli.git
cd batcli
```

### Globaali komento (valinnainen)

Tee `batcli`-komennosta käytettävä mistä tahansa hakemistosta:

```bash
# Tee skriptistä suoritettava
chmod +x batclient.py

# Luo ~/bin-hakemisto ja lisää se PATH:iin (jos ei jo tehty)
mkdir -p ~/bin
echo 'export PATH="$HOME/bin:$PATH"' >> ~/.zshrc  # tai ~/.bashrc bashille

# Luo symlink
ln -sf "$(pwd)/batclient.py" ~/bin/batcli

# Lataa shell-asetukset uudelleen
source ~/.zshrc  # tai ~/.bashrc
```

Nyt voit ajaa `batcli`-komennon mistä tahansa hakemistosta.

### Valinnainen: Automaattinen kirjautuminen

```bash
cp .env_sample .env
# Muokkaa .env-tiedostoon omat tunnuksesi
```

Automaattinen kirjautuminen toimii vain `.env`:n palvelimella (oletus bat.org:23). `/connect` muulle palvelimelle ei lähetä tunnuksiasi.

### Valinnainen: Automaattinen loggaus

Ota automaattinen sessioiden tallennus käyttöön lisäämällä `.env`-tiedostoon:

```bash
AUTO_LOG=true
LOG_DIR=/polku/logeihin  # Valinnainen, oletus: logs/
```

### Valinnainen: Emoji-indikaattorit

Käytä emojeja tekstin sijaan status-palkissa:

```bash
STATUS_EMOJI=true  # Näyttää 📝 🐛 tekstien LOG DBG sijaan
```

### Valinnainen: Valkoinen korostus

Monessa fontissa ei ole lihavaa leikkausta, joten korostettu valkoinen voi näyttää tavalliselta tekstiltä. BatCLI merkitsee sen oletuksena tummanharmaalla taustalla (vaatii 256 värin päätteen). Kokeile tapoja komennolla `/highlight <tapa>` ja tallenna valinta `.env`-tiedostoon:

```bash
HIGHLIGHT=background  # background, bright, yellow, underline tai off
```

## Käyttö

```bash
# Jos asennettu globaalisti:
batcli

# Tai aja suoraan projektihakemistosta:
python3 batclient.py
```

### Pikanäppäimet

| Näppäin | Toiminto |
|---------|----------|
| Enter | Lähetä komento |
| Vasen/Oikea | Siirrä kursoria |
| Ylös | Siirry rivin alkuun |
| Alas | Siirry rivin loppuun |
| Ctrl-P | Edellinen komento historiasta |
| Ctrl-N | Seuraava komento historiasta |
| Ctrl-A | Siirry rivin alkuun |
| Ctrl-E | Siirry rivin loppuun |
| Ctrl-U | Tyhjennä rivi |
| Ctrl-K | Poista kursorista rivin loppuun |
| Page Up/Down | Vieritä tulostushistoriaa |
| Home/End | Vieritä alkuun/loppuun |

### Komennot

Kaikki `/`-alkuiset komennot käsitellään clientissa. Käytä `//` lähettääksesi `/` palvelimelle (esim. `//who` lähettää `/who`).

| Komento | Toiminto |
|---------|----------|
| `/help` | Näytä ohje |
| `/clear` | Tyhjennä näyttö |
| `/theme [nimi]` | Vaihda väriteema (default, matrix, amber, solarized) |
| `/highlight [tapa]` | Valitse valkoisen korostuksen tapa (background, bright, yellow, underline, off) |
| `/keychain [set\|remove]` | Näytä, tallenna tai poista salasana avainnipusta |
| `/connect [host] [port]` | Yhdistä palvelimelle (käyttää .env:iä tai oletusta bat.org:23) |
| `/disconnect` | Katkaise yhteys (jää konsoliin) |
| `/log [on\|off]` | Aloita/lopeta sessioiden tallennus |
| `/alias [nimi] [cmd]` | Luo tai listaa aliakset |
| `/alias -d <nimi>` | Poista alias |
| `/debug on\|off` | Debug-tilan vaihto |
| `/quit` | Poistu clientista |

## Testit

Aja yksikkötestit (eivät vaadi verkkoyhteyttä eivätkä päätettä):

```bash
python3 -m unittest discover -s tests
```

## Tietoturvahuomautus

Telnet on salaamaton protokolla. Tunnuksesi lähetetään selkokielisinä. Tämä on MUD-protokollan rajoitus, ei tämän clientin. Käytä MUD-peleissä uniikkeja salasanoja.

## Lisenssi

MIT

## Linkit

- [BatMUD](https://www.bat.org) - Peli
- [BatMUD Wiki](https://batmud.fandom.com) - Pelin wiki
