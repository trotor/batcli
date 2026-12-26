# BatCLI

A simple terminal-based MUD client for [BatMUD](https://www.bat.org) (bat.org:23).

> :finland: [Lue ohjeet suomeksi](README_FI.md)

![BatCLI screenshot](assets/screenshot.png)

## Features

- Telnet connection to BatMUD
- ANSI color support
- ISO-8859-1 character encoding (Nordic characters)
- Unicode input support
- Command history (Ctrl-P / Ctrl-N)
- Line editing with cursor movement
- Scroll back through output history
- **Line wrapping**: Long lines wrap to the screen width at word boundaries, nothing gets cut off
- **Stable scrollback**: While you read older text, new output does not push the view; the status bar shows how many rows are unread
- **Keychain password**: Store the password in the OS keychain with `/keychain set` instead of plain text in `.env`
- Auto-login from .env file
- **Prompt hold**: MUD prompt (IAC GA/EOR) displayed on input line
- **Password hiding**: Input hidden when server requests password
- **Connection handling**: Clear messages on disconnect or connection errors
- **Debug mode**: View raw telnet data with `/debug on`
- **Session logging**: Save sessions to file with `/log`
- **Auto-logging**: Automatically start logging on connect via .env
- **User aliases**: Create shortcuts for commands with `/alias`
- **White highlight**: Highlighted white text gets its own background so it stands out from normal text, adjustable with `/highlight`
- **Color themes**: Switch the color palette with `/theme` (default, matrix, amber, solarized)
- **Auto-reconnect**: Automatically reconnects with backoff on unexpected disconnect (disable with `AUTO_RECONNECT=false`)

## Requirements

- Python 3.7+
- No external dependencies (uses only standard library)

## Installation

```bash
git clone https://github.com/trotor/batcli.git
cd batcli
```

### Global command setup (optional)

Make `batcli` available as a command from anywhere:

```bash
# Make the script executable
chmod +x batclient.py

# Create ~/bin directory and add to PATH (if not already done)
mkdir -p ~/bin
echo 'export PATH="$HOME/bin:$PATH"' >> ~/.zshrc  # or ~/.bashrc for bash

# Create symlink
ln -sf "$(pwd)/batclient.py" ~/bin/batcli

# Reload shell config
source ~/.zshrc  # or ~/.bashrc
```

Now you can run `batcli` from any directory.

### Optional: Auto-login setup

```bash
cp .env_sample .env
# Edit .env with your credentials
```

Auto-login only happens on the server configured in `.env` (default bat.org:23). `/connect` to another server never sends your credentials.

### Optional: Auto-logging

Enable automatic session logging by adding to your `.env`:

```bash
AUTO_LOG=true
LOG_DIR=/path/to/logs  # Optional, defaults to logs/
```

### Optional: Emoji status indicators

Use emoji instead of text in status bar:

```bash
STATUS_EMOJI=true  # Shows 📝 🐛 instead of LOG DBG
```

### Optional: White highlight

Many fonts have no bold face, so highlighted white can look like normal text. BatCLI marks it with a dark gray background by default (needs a 256-color terminal). Try the options with `/highlight <mode>` and keep one in `.env`:

```bash
HIGHLIGHT=background  # background, bright, yellow, underline or off
```

## Usage

```bash
# If installed globally:
batcli

# Or run directly from the project directory:
python3 batclient.py
```

### Keyboard shortcuts

| Key | Action |
|-----|--------|
| Enter | Send command |
| Left/Right | Move cursor |
| Up | Move to beginning of line |
| Down | Move to end of line |
| Ctrl-P | Previous command from history |
| Ctrl-N | Next command from history |
| Ctrl-A | Move to beginning of line |
| Ctrl-E | Move to end of line |
| Ctrl-U | Clear line |
| Ctrl-K | Delete from cursor to end |
| Page Up/Down | Scroll output history |
| Home/End | Scroll to top/bottom |

### Commands

All commands starting with `/` are handled by the client. Use `//` to send a literal `/` to the server (e.g., `//who` sends `/who`).

| Command | Action |
|---------|--------|
| `/help` | Show help |
| `/clear` | Clear the screen |
| `/theme [name]` | Change color theme (default, matrix, amber, solarized) |
| `/highlight [mode]` | Choose how highlighted white is shown (background, bright, yellow, underline, off) |
| `/keychain [set\|remove]` | Show, store or remove the password in the OS keychain |
| `/connect [host] [port]` | Connect to server (uses .env or defaults to bat.org:23) |
| `/disconnect` | Disconnect from server (stays in console) |
| `/log [on\|off]` | Start/stop session logging |
| `/alias [name] [cmd]` | Create or list aliases |
| `/alias -d <name>` | Delete an alias |
| `/debug on\|off` | Toggle debug mode |
| `/quit` | Exit the client |

## Tests

Run the unit tests (no network or terminal required):

```bash
python3 -m unittest discover -s tests
```

## Security Note

Telnet is an unencrypted protocol. Your credentials are transmitted in plain text. This is a limitation of the MUD protocol, not this client. Use unique passwords for MUD games.

## License

MIT

## Links

- [BatMUD](https://www.bat.org) - The game
- [BatMUD Wiki](https://batmud.fandom.com) - Game wiki
