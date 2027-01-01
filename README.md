<img src="docs/icon.png" width="96" align="right" alt="">

# JVC NZ Aperture Sweeper

A Windows app that measures a JVC laser projector at every lens aperture, 0 to -15. At each one it
calibrates white, then records brightness, contrast, the gains it took and the color of red, green and
blue, so you can pick the aperture with the balance you like.

> [!WARNING]
> **This app has not been fully tested. Use it at your own risk. There is no warranty of any kind.**
>
> It changes settings on your projector and PGenerator while it measures, and is made to put them back, but
> that cannot be promised. Write down the picture settings you care about first. Earlier versions did two
> full runs on a DLA-NZ500. The newest parts, among them the color filter, switching picture modes, putting
> LD Power and Dynamic Control back, and the search for where the gains start to work, have only been tested
> on a simulator. Nobody has run it on a DLA-NZ700 yet. It is not made or supported by JVC.

![The app with a finished sweep of a DLA-NZ500](docs/screenshot.png)

It talks straight to the projector and the PGenerator over your network, sets both up by itself, and is made
to put them back the way it found them. Nothing else is needed: no home automation, no JVC software.

| Projector | |
|---|---|
| DLA-NZ500, RS1200 | Two full runs on a real one, with earlier versions |
| DLA-NZ700, RS2200 | Same network commands and the same settings. Supported, but **nobody has run it on one yet**: please open an issue and say how it went |
| NZ7, NZ8, NZ9, NZ800, NZ900 | They use the same commands. Not tested |
| Any other | Refused: the app changes nothing on a model it doesn't know |

**The NZ700's color filter.** You choose whether to measure with it out of the light or in it, at the top of
the app (it only shows for models that have one). Out is *Color Profile BT.2020 (Normal)*, in is *BT.2020
(Wide)*; the app sets the one you chose and gives you back your own profile afterwards, filter and all. The
light is a different one with the filter in, so each choice has its own correction file, which the app
switches with it if both are on your computer, and its own session. The report says which it was.

## What you need

- Windows 10 or 11
- A PGenerator (a Raspberry Pi pattern generator) whose picture reaches the projector, straight or through a
  receiver. Tested with PGenerator 1.5. [PGenerator+](https://github.com/BigShoots/PGenerator-Plus) is a free,
  maintained version of it; it should answer the same commands, but that is not tested
- An i1 Display Pro or a similar colorimeter with a diffuser, on a stand
- [ArgyllCMS](https://www.argyllcms.com/), which is free and reads the meter. Unzip it in Downloads and the app finds it
- A correction file (CCSS) for your projector model. You can go without: contrast is fine, colors will be off

## Starting

Download **JVC-NZ-Aperture-Sweeper.exe** from the [latest release](https://github.com/pixelpusher15/jvc-nz-aperture-sweeper/releases/latest)
and double-click it. There is nothing to install. Windows will probably say it protected your PC, because the
app isn't signed: choose *More info*, then *Run anyway*. The app opens its setup window and looks for the
projector and the PGenerator on the networks this computer is on:

| Line | What the app does |
|---|---|
| Projector | Found by itself. Network control has to be on in the projector's menu. If it has a network password, the app asks for it |
| Pattern generator | Found by itself |
| ArgyllCMS | Found by itself on the PATH, with JVC's calibration software, or in Downloads; otherwise a button opens its download page |
| Meter | Found by itself when plugged in. With several, you choose |
| Correction file | Found by itself if there is one for your model; *Choose* lists them all |

Each line turns green when it is ready. *Settings* opens the same window later, and has a button for the
folder with your results (`%LOCALAPPDATA%\JVC NZ Aperture Sweeper`).

**Measuring.** Let the projector run for 15 to 20 minutes, best at LD Power 100, then three steps:

1. **Meter on the screen**: press Measure, aim by the live nits, then Measure here.
2. **Meter in the beam**, diffuser on: press Measure, place it by the live lux, then Measure here. The diffuser correction is made from these two.
3. **Sweep every aperture**: choose the target white and press Run sweep. The report is made at the end.

While a step runs, the parts it does on its own are listed under it (connecting, setting up, each
reading, putting the projector back, the correction, the report), each ticked off as it finishes, with a
progress bar for the readings and the apertures and an estimate of the time left.

**Target white** is any x, y you type, with D75, D70, D65, D60 and DCI one click away. **Color
Temp to use** is the one color temperature whose gains the app changes, Custom1 or Custom2. The choice is
remembered.

The rest happens by itself: the projector is checked when the app opens and before each measurement,
a session starts when needed, and the projector is put back as it was found after each step. Once a
correction exists, a later run can go straight to step 3; steps 1 and 2 make a fresh one.

The right side shows the results as they come in: contrast at the open and closed aperture, a
contrast chart, and a table of every aperture's gains, white error, contrast and light.

- **Password:** if the projector has a network password, the app asks for it in a small box the first
  time it needs it, or in the setup window. Once the projector accepts it, it is kept in
  your system's password store and you are not asked again.
- **Stop** ends a step at once and puts everything back. Closing the window does the same. After a sweep that
  was stopped, *Open report* makes the report from what was measured.
- **If something goes wrong in the middle** (the projector lost its network, the computer crashed), how
  everything was is noted, and the app offers to restore it the next time it opens. You can also keep the
  settings as they are then. It won't measure until you have chosen. *Restore settings* does it any time.
- **Leave the remote alone during a run.** If the picture mode or Color Temp is changed on the projector, the
  app stops rather than write to the wrong one.

## Running it from the source

With Python 3, download the files here (*Code*, then *Download ZIP*) and double-click **Start Aperture
Sweeper**; it offers to get the packages it needs. Settings and results then stay in that folder. The app runs
`sweeper.py` for each step, so everything below also works from a command line. `build-tools/build.py` makes
the .exe.

1. Install Python 3, then numpy, keyring and pillow (`pip install -r requirements.txt`).
2. Fill in the settings in the app, or copy `config.example.json` to `config.json` and fill it in. git
   leaves `config.json` out.

| Setting | What it is |
|---|---|
| `projector` | The projector's network address. Network control must be on in its menu |
| `pgenerator` | The PGenerator's address |
| `ccss` | Path to the CCSS file for your model, or `none` |
| `meter` | The meter's name as Argyll lists it. Empty: the first one |
| `spotread` | Path to ArgyllCMS's `spotread`. Empty: found by itself |
| `filter` | `out` (the default) or `in`: where the color filter is while measuring, on models that have one |
| `model_name` | Name for reports, if the tool doesn't know your model code (it shows a note if so) |
| `aperture_min` | The lowest aperture, -15 on the models known so far |
| `password_style` | `hash` (the default) for newer models such as the NZ500 and NZ700; `plain` for the 2021 models such as the NZ7, NZ8 and NZ9, whose password login is a menu setting that sends it unscrambled. If one is refused, try the other |

Any setting can also be given as an environment variable: `SWEEP_` and the name in capitals, such as
`SWEEP_PROJECTOR`. `SWEEP_SIM=1` runs everything against a simulated projector and meter, for testing; it keeps its sessions in `sessions-sim`.

## What it sets by itself

The same for both baselines and the sweep, so everything is measured in one state:

| Where | Setting |
|---|---|
| PGenerator | RGB, full range (0-255), BT.2020, SDR |
| Projector | Color Profile BT.2020 (Normal), or BT.2020 (Wide) with the color filter in; Input Level Enhanced (0-255). If the picture mode doesn't take BT.2020: picture mode Natural |
| Projector | LD Power 100 |
| Projector | Color Temp Custom1 or Custom2, Correction High Bright, gains 0 0 0, offsets 0 0 0 |

Each picture mode has its own settings; both modes get theirs back.

The gains then change at each aperture of the sweep, aperture 0 included. The projector's own settings go
back after every step. The PGenerator, LD Power and Dynamic Control (off while measuring) stay changed between
the steps, and go back when the sweep is finished, on *Restore settings* or Stop, or when the app closes. The
tool notes what the projector says it receives, and warns if it isn't BT.2020 in RGB.

Before it changes anything, the tool notes how it was, and with which picture mode, in
`sessions/projector-as-found.json`. Something it can't read, it doesn't change. If that note is damaged, it
stops and says so. Finish or restore a run
before you go on with another copy of the app (the .exe instead of the source, or another Windows user's):
each keeps its own note. Only one copy can change things at a time, and the white window is taken down if
placing the meter is left open for 15 minutes.

## How it works

1. **Screen baseline.** Meter on the screen (spotread `-p`). The tool sets aperture 0 and the
   settings above, then reads a 10% white, red, green and blue, twice each.
2. **Beam baseline.** Move the meter into the beam facing the lens, diffuser over the sensor
   (spotread `-a`). The same eight readings.
3. **Fit.** From the two baselines the tool makes one 3x3 correction that turns a diffuser reading into
   the screen reading. It covers every aperture, because the aperture changes how much light there is,
   not its color. It also folds in your screen's own tint, so the correction belongs to that screen.
   The red, green and blue readings are why it can correct every color, not only white.
4. **Sweep.** The meter stays in the beam. For each aperture, the tool:
   - sets the aperture and waits for the motor
   - reads white and works out the Gain red, green and blue that make it D65 (one channel stays at
     its highest, because the gains only go down)
   - first finds, once per sweep, where each gain starts to work (about 20 seconds). On an NZ500 red does
     nothing from 0 to about -16: full white looks the same anywhere in there, but darker grays would turn
     reddish, so the gain is kept at the point where it starts to work
   - sets those gains and reads white again to check them, until white is within dE 0.5 (ITP),
     usually in 1 or 2 rounds
   - reads black twice, white once more, then red, green and blue (to see whether the aperture moves
     the gamut): contrast is the 10% white window against a full black
     screen, and the last white shows whether the picture moved meanwhile

   At the first aperture it also reads red, green and blue once in the sweep's color temperature. The
   gain math only needs the primaries' colors, and those don't change with aperture or gain.
   Each aperture starts from the gains the one before it ended on.
5. **Restore.** When a run ends, or stops with an error, everything goes back in the picture mode it came from,
   and each setting is read back to check. If one setting can't be put back, the others still are. If the projector
   is off, on another input, or won't go to the picture mode it was in, nothing is. Either way the tool says so
   and keeps the note, so `restore` can try again. `restore --forget` keeps the settings as they are now instead.
   `--keep` leaves the last settings in place until `restore`.

The tool changes only the settings listed above, the aperture, and the gains and offsets of the one mode you
choose. Gamma is put back if it changed along with something else.
It checks each change by reading it back: the projector ignores what it won't take, without saying so.
It saves nothing to the projector's calibration memory.

## Before a run

- Projector on for 15 to 20 minutes, best at LD Power 100 (recommended). The tool sets LD Power to 100 if it
  isn't, and says so if the light is still changing during a baseline.
- If Dynamic Control is on, the app offers to turn it off, and turns it back on when the sweep is finished
  or you close the app. The tool won't measure without a signal.
- The PGenerator's picture showing on the projector. If it goes through a receiver, that has to pass it on
  unchanged.
- Other calibration software closed: it holds the meter.
- **Nothing else connected to the projector over the network**, such as home automation or a control
  system: it takes one connection at a time and refuses the tool while another is connected.
- **Network password.** If the projector has one, the tool asks for it the first time it connects
  (run it in a terminal such as PowerShell; nothing shows as you type). Once the projector accepts it,
  it is kept in your system's own password store: Windows Credential Manager, the macOS Keychain, or
  the Linux keyring. It is never written to a file, printed or put in a session. If the projector
  later refuses it, the tool asks again and replaces it. `password` enters or changes it on its own;
  `password --forget` removes it.

## Brightness on screen

The screen baseline reads nits (cd/m2) and the beam baseline reads lux from the same white, so their
ratio turns any later lux into nits on that screen: if 3,000 lux goes with 200 nits, 1,500 lux is 100.
The nits at each aperture are estimates made that way. They hold while the meter, zoom and screen stay
as they were for the two baselines. With a correction saved from an earlier session the meter has been
moved since, so nits are left out and light is shown as a share of aperture 0. Contrast is the
projector's own: light in the room lowers it on the screen.

*Contrast vs. brightness*, in the app and the report, shows what each aperture costs in light and gives in
contrast.

## The report

Made at the end of a sweep, as a picture and a web page; *Open report* shows it. This one is a DLA-NZ500:

![A finished report](docs/report.png)

In this run red's gain reads 0 from -11 to -15. That was a mistake since fixed: read it as about -16.

## What is saved

Each session has a folder in `sessions`. No measurement is ever deleted by the tool.

| File | What is in it |
|---|---|
| `measurements.jsonl` | Every single reading, saved the moment it is taken: raw and corrected XYZ, lux or nits, the meter's own output, pattern, aperture, gains, color temperature, picture settings |
| `measurements.csv` | The same for a spreadsheet, updated when a step ends |
| `results.csv` | One line per aperture: contrast, nits, lux, gains, white error, and the red, green and blue points |
| `session.json` | Everything the app itself needs |

The red, green and blue readings are taken in Color Profile BT.2020, which is wider than the projector,
so they show close to its own gamut.

## Placing the meter

- **Screen:** on its stand facing the screen, aimed at the middle of the 10% window. Step 1
  shows live nits while you aim it, and says when the reading is steady.
- **Beam:** diffuser over the sensor, the meter in the beam facing the lens, inside the white window.
  Step 2 shows live lux while you place it (`baseline --pos beam --aim` on the command line). Get it as
  bright as the meter takes: black at the closed apertures is thousands of times darker, and with too
  little light the meter can only count single pulses, so contrast comes out in coarse steps. The
  gauge aims for 10,000 to 15,000 lux. X-Rite rates the i1 Display Pro to 5,000 lux; in practice it has
  stayed accurate to about 15,000. ArgyllCMS itself only stops near 36,000, which is no promise, so
  the tool checks that red, green and blue still add up to white, as they do on the screen, and says so
  if they don't. A contrast marked ≈ is one where black was still at the meter's limit.
  The beam baseline is the brightest case, so if it reads, the sweep will too. **Leave the meter where
  it is from the beam baseline to the end of the sweep.** Colors are right anywhere in the beam, but
  brightness figures are only right at that spot.

## The gain mode

The color temperature High Bright can carry adjustments of its own, so it is not a clean start. A custom
mode with its Correction at High Bright and its gains and offsets at 0 is: that is the projector's white
with nothing taken away. Both baselines and the sweep start there, in the one mode you choose (Custom1 or
Custom2), and no other mode's gains are touched. As a check, the sweep's first white is compared with the
one from the baseline.

Some projectors may not say what a custom mode's Correction is. The tool then leaves it alone, because it
couldn't put it back, and asks you to set it to High Bright in the projector's menu (in the app, a box
says how; on the command line, add `--correction-ready` once it is set). You then set it back yourself.

## Time

About a minute for each baseline, one meter move, then about a minute per
aperture. About 20 minutes in all.

## Commands

Run with `python sweeper.py ...` (from any folder). The report image is made with Microsoft Edge, if it
is installed; `report.html` opens in any browser.

| Command | What it does |
|---|---|
| `check [--meter screen\|beam]` | Projector settings, pattern generator, meter files; with `--meter`, one white reading |
| `new NAME` | Starts a session |
| `window [--off]` | Puts the white window up, to aim the meter |
| `dynamic-off` | Turns Dynamic Control off until `restore` |
| `baseline --pos screen` | Screen baseline |
| `baseline --pos beam` | Beam baseline |
| `fit` | The diffuser correction, with how far the diffuser moves each color |
| `sweep [--mode custom1\|custom2] [--white x,y] [--apertures 0,-1,-2] [--redo] [--keep]` | Calibrate white and measure contrast at each aperture. Apertures already done to the same target in the same mode are skipped unless `--redo` |
| `report` | `results.csv`, `report.html` and `report.png` in the session folder |
| `restore [--from ADDRESS] [--not-from ADDRESS] [--forget]` | Puts the projector back as it was found, if a run could not. `--from`: its address has changed since then. `--not-from`: the run cut off at that address was on another projector |
| `password [--forget]` | Enter or change the projector's network password, or remove the saved one |

Sessions are saved in `sessions/<name>/` next to the script (git leaves that folder out): every raw
reading, with its time, aperture, color temperature and gains, is in `session.json`. The latest
correction is also kept as `sessions/diffuser_correction.json`; a later sweep in a new session uses it
if that session has no baselines of its own. It belongs to the correction file and meter it was made
with: with another of either, the baselines have to be done again. Reading a baseline again makes the
correction and sweep built on the old one void (the old sweep stays in `session.json`). The `sessions` setting puts them somewhere else.

## License

[MIT](LICENSE): use it, change it and share it freely, with the credit kept and without any warranty.
