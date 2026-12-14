# trvext

A [G-Earth](https://github.com/sirjonasxx/G-Earth) extension that keeps track
of the players in the current Habbo room and alerts you when something
happens around you.

## Features

- **Room tracking**: name, motto, user id, position and facing direction of
  every player (pets and bots are ignored).
- **Wave alert**: a player whose motto contains `DIC` waves at you.
- **Whisper alert**: someone whispers to you (whispers coming from your own
  room index, such as wired messages, are ignored).
- **Speech alert**: someone talks exactly 2 tiles behind you.
- **Always shout**: normal chat messages are re-sent as shouts.
- **Hidden typing**: other players never see your "typing..." bubble.

Alerts are shown as a local whisper (only you see it), flash the Habbo
window's taskbar entry and, while the Habbo window is not focused (minimized
or behind another window), ring until you open it.

## Chat commands

Typed in chat, shout or whisper. They are blocked, so nothing reaches the
hotel.

| Command     | Effect                              |
|-------------|-------------------------------------|
| `:aceno`    | Toggle the wave alert               |
| `:sussurro` | Toggle the whisper alert            |
| `:fala`     | Toggle the speech alert             |
| `:status`   | Show the state of every alert       |

## Requirements

- Python 3.11+
- For desktop alerts, one of:
  - Linux with an X11 session and the `ss`, `wmctrl`, `xprop` and `paplay`
    tools;
  - Windows 10 or later (nothing to install: the standard library is
    enough). The alert sound must be a WAV file.

## Setup

```bash
python3 -m venv venv
venv/bin/pip install -r requirements.txt
```

On Windows (PowerShell or `cmd`):

```bat
py -m venv venv
venv\Scripts\pip install -r requirements.txt
```

## Running

Start G-Earth, then run the extension as your desktop user (on Linux not as
root, or it cannot reach your windows and audio):

```bash
python3 trvext.py -p 9092
```

On Windows: `py trvext.py -p 9092`.

`trvext.py` uses the `venv` next to it when there is one, so any Python 3.11+
can start it, from any folder.

`9092` is G-Earth's extension port. Approve the connection in G-Earth's dialog.

## Configuration

- `trvext/config.py` — `Packets` holds the packet names or ids. A name that
  does not exist on the hotel fails silently; replace it with the numeric id
  shown by G-Earth. `Settings` holds the tunable behaviour (motto filter,
  distance, sound, intervals, shout and typing options).

## Project layout

| Module          | Responsibility                                     |
|-----------------|----------------------------------------------------|
| `../trvext.py`  | Launcher: runs the extension with the project's venv |
| `extension.py`  | Packet handlers and the `main` entry point         |
| `room.py`       | Room model: players, positions, "behind" check     |
| `parsers.py`    | Validating parsers for `Users` and `UserUpdate`    |
| `commands.py`   | Alert toggles and chat commands                    |
| `notifier.py`   | Local notice whispers and desktop alert dispatch   |
| `desktop/`      | Window flashing and alert sound (Linux/X11, Windows) |
| `text.py`       | Packet text decoding and echo recognition          |
| `console.py`    | Coloured terminal log                              |
| `config.py`     | Metadata, packet identifiers and settings          |
