# dotfiles-scripts

Helper scripts for Hyprland (Lua config) on PipeWire.

## audio

`audio` switches between three audio outputs that are all connected at once. It controls overall and per-app volume, and it can set the left and right channels separately to fix balance.

| Output | Device |
|---|---|
| Speaker (front) | onboard sink, port `analog-output-headphones` |
| Headphones (rear) | onboard sink, port `analog-output-lineout` |
| EarPods (USB) | USB sink `alsa_output.usb-Apple__Inc._EarPods*` |

The sink and port names are at the top of `audio`. Change them there if your hardware is different.

### Commands

| Command | What it does |
|---|---|
| `audio cycle` | Switch front → rear → USB → front. Missing outputs are skipped. Playing streams move to the new output. |
| `audio up` / `down` | System volume ±5%. A left/right difference is kept as a fixed ratio. |
| `audio left-up` / `left-down` | Left channel only, ±2% (on any output). A step that would reach or cross the other channel stops exactly on it. |
| `audio right-up` / `right-down` | Right channel only, ±2% (on any output) |
| `audio mute` | Mute or unmute the current output only |
| `audio window-up` / `window-down` | Volume of the focused window's app, ±5%, same on L and R. Covers all of the app's streams. |
| `audio reset` | Current output: system 50%, balance centered (L = R), unmuted. Focused app: 100%. |
| `audio show` | Detailed popup for 6 s: output, L/R levels, balance in dB, mute, and focused app |

Volume is capped at 150%. Each adjustment shows a popup for 1.5 s with the output, the system level (one value when L = R), the focused app's level, and a bar for the value you changed.

The system level shows one value only when L and R are exactly equal. That means the same integers were sent to PipeWire and the device reported the same values back. Otherwise both values show with one decimal, e.g. `L 80.0%  R 80.5%`.

The bar covers 0 to 100%. Above 100%, the bar stays full and an orange overlay grows from the left (150% fills half). mako's background fill does the same through the `audio.boost` category.

### Remembered settings

Each output keeps its own volume, left/right ratio and mute state in `${XDG_STATE_HOME:-~/.local/state}/audio/state.json`. Cycling restores them. Changes made in other tools, such as pavucontrol, are picked up on the active output. Per-app volume is remembered by WirePlumber.

### Requirements

- PipeWire with `pipewire-pulse` (`pactl`), `amixer`, Hyprland (`hyprctl`) and Python 3 (stdlib only)
- [mako](https://github.com/emersion/mako) for styled popups. Without a notification daemon, popups fall back to `hyprctl notify`.

Start mako for the current session:

```sh
hyprctl dispatch 'hl.dsp.exec_cmd("mako")'
```

To start it at login, add `hl.exec_cmd("mako")` to the `hyprland.start` callback in `~/.config/hypr/conf/autostart.lua`.

Popups use one of four categories: `audio`, `audio.muted`, `audio.boost` (above 100%) and `audio.muted.boost`. Example `~/.config/mako/config` sections (gruvbox):

```ini
[app-name=audio category=audio.muted]
border-color=#CC241D

[app-name=audio category=audio.muted.boost]
border-color=#CC241D

# The background is the full base fill; the progress fill (level - 100) is the orange overlay.
[app-name=audio category=audio.boost]
background-color=#324748E6
progress-color=over #D65D0E99

[app-name=audio category=audio.muted.boost]
background-color=#324748E6
progress-color=over #D65D0E99
```

### Keybinds

Example for `~/.config/hypr/conf/binds.lua`:

```lua
local audio = "~/.config/scripts/audio "
-- System volume (keeps the L/R difference)
hl.bind("XF86AudioRaiseVolume", hl.dsp.exec_cmd(audio .. "up"), { locked = true, repeating = true })
hl.bind("XF86AudioLowerVolume", hl.dsp.exec_cmd(audio .. "down"), { locked = true, repeating = true })
-- Focused window's app volume
hl.bind("CTRL + XF86AudioRaiseVolume", hl.dsp.exec_cmd(audio .. "window-up"), { locked = true, repeating = true })
hl.bind("CTRL + XF86AudioLowerVolume", hl.dsp.exec_cmd(audio .. "window-down"), { locked = true, repeating = true })
-- Left / right channel alone (any output)
hl.bind("ALT + XF86AudioRaiseVolume", hl.dsp.exec_cmd(audio .. "left-up"), { locked = true, repeating = true })
hl.bind("ALT + XF86AudioLowerVolume", hl.dsp.exec_cmd(audio .. "left-down"), { locked = true, repeating = true })
hl.bind("SUPER + XF86AudioRaiseVolume", hl.dsp.exec_cmd(audio .. "right-up"), { locked = true, repeating = true })
hl.bind("SUPER + XF86AudioLowerVolume", hl.dsp.exec_cmd(audio .. "right-down"), { locked = true, repeating = true })
-- Mute current output, cycle outputs, reset, show detailed settings
hl.bind("XF86AudioMute", hl.dsp.exec_cmd(audio .. "mute"), { locked = true })
hl.bind("ALT + XF86AudioMute", hl.dsp.exec_cmd(audio .. "reset"), { locked = true })
hl.bind("SHIFT + XF86AudioMute", hl.dsp.exec_cmd(audio .. "cycle"), { locked = true })
hl.bind("CTRL + XF86AudioMute", hl.dsp.exec_cmd(audio .. "show"), { locked = true })
```

Reload with `hyprctl reload`.

### Tests

```sh
python3 tests/test_audio.py
```

The tests use fake `pactl`, `hyprctl`, `amixer` and `notify-send` commands, so they never change real audio.
