# NZ500 aperture sweep

Measures a JVC DLA-NZ500 at every lens aperture (0 to -15) at LD Power 100. It calibrates white to D65
at each one, then records contrast and light. It needs only the projector, a PGenerator, an
i1 Display Pro with ArgyllCMS's spotread, and the NZ500 CCSS. No Home Assistant: the tool drives the
projector over JVC's own network control.

Everything uses 10% windows from the PGenerator, and the meter always uses the NZ500 CCSS
(`JVC_DLA-NZ500_Laser100.ccss`). Argyll takes only one correction file per reading, so the tool applies
the diffuser correction itself, on top of the CCSS reading.

## How it works

1. **Screen baseline.** Meter on the screen (spotread `-p`). The tool sets aperture 0 and Color Temp
   High Bright, then reads a 10% white, red, green and blue, twice each.
2. **Beam baseline.** Move the meter into the beam facing the lens, diffuser over the sensor
   (spotread `-a`). The same eight readings.
3. **Fit.** From the two baselines the tool makes one 3x3 correction that turns a diffuser reading into
   the screen reading. It covers every aperture, because the aperture changes how much light there is,
   not its color. It also folds in your screen's own tint, so the correction belongs to that screen.
   The red, green and blue readings are why it can correct every color, not only white.
4. **Sweep.** The meter stays in the beam. For each aperture, the tool:
   - sets the aperture and waits for the motor
   - reads white and works out the Gain red, green and blue that make it D65 (the brightest channel
     stays at 0, because the gains only go down)
   - sets those gains and reads white again to check them, until white is within dE 0.5 (ITP),
     usually in 1 or 2 rounds
   - reads black twice and white once more: contrast is the 10% white window against a full black
     screen, and the last white shows whether the picture moved meanwhile

   At the first aperture it also reads red, green and blue once in the sweep's color temperature. The
   gain math only needs the primaries' colors, and those don't change with aperture or gain.
   Each aperture starts from the gains the one before it ended on.
5. **Restore.** When the sweep ends, or if it stops with an error, the tool puts back the aperture,
   the color temperature and the gains it found at `new`. `--keep` leaves the last settings in place.
   `restore` does it by hand.

The tool changes only the aperture, Color Temp and Gain red/green/blue, and checks each change by
reading it back: the projector ignores what it won't take, without saying so. It never touches the
laser current and saves nothing to the projector's calibration memory.

## Before a run

- Projector on and at **LD Power 100 for over an hour**. This matters most for the two baselines,
  because they are compared with each other. The tool warns if fewer minutes have passed, and if the
  laser current changes during a session.
- Picture mode Natural, Color Profile BT.709, gamma 2.4, Dynamic Control off. `check` shows them.
- Receiver on input **PGen**.
- AutoCal and HCFR closed: either one holds the meter.
- **Home Assistant's JVC integration off** (or any other controller): the projector takes one
  network connection at a time and refuses the tool while another is connected.
- **Network password.** If the projector has one, put it on one line in
  `%USERPROFILE%\.nz500-aperture\projector-password.txt`, or set `NZAP_JVC_PASSWORD_FILE` to another
  file, or set `NZAP_JVC_PASSWORD`. Keep it out of any repository. The tool hashes it as JVC requires
  and never prints or saves it.

## Placing the meter

- **Screen:** on its stand facing the screen, aimed at the middle of the 10% window, as for HCFR.
- **Beam:** diffuser over the sensor, the meter in the beam facing the lens, inside the white window.
  Not right at the lens: the light there can be too much for the meter, and the tool says so if it is.
  The beam baseline is the brightest case, so if it reads, the sweep will too. **Leave the meter where
  it is from the beam baseline to the end of the sweep.** Colors are right anywhere in the beam, but
  brightness figures are only right at that spot.

## Gains in 6500K or Custom1

JVC's specification says the gain commands work in Custom1 and Custom2 (and the HDR color
temperatures). The menu lets you change gains in 6500K too, so the sweep tries 6500K first. Before it
measures anything, it moves one gain a step and back. If the projector refuses, the tool stops and
says so: run `sweep --temp custom1` instead. Custom1's own gains are noted first and put back at the
end.

## Time

After the hour of warm-up: about a minute for each baseline, one meter move, then about 45 seconds per
aperture. About 15 to 20 minutes in all.

## Commands

Needs Python 3 with numpy (`pip install -r requirements.txt`). Run with `python aperture.py ...`
(from any folder). The report image is made with Microsoft Edge, if it is installed.

| Command | What it does |
|---|---|
| `check [--meter screen\|beam]` | Projector settings, pattern generator, meter files; with `--meter`, one white reading |
| `new NAME --ld100-since "2026-12-29 18:30"` | Starts a session and notes the settings to put back |
| `baseline --pos screen` | Screen baseline |
| `baseline --pos beam` | Beam baseline |
| `fit` | The diffuser correction, with how far the diffuser moves each color |
| `sweep [--temp 6500k\|custom1] [--apertures 0,-1,-2] [--redo] [--keep]` | Calibrate white and measure contrast at each aperture. Apertures already done are skipped unless `--redo` |
| `report` | `results.csv`, `report.html` and `report.png` in the session folder |
| `restore` | Puts the settings back by hand |

Sessions are saved in `sessions/<name>/` next to the script (git leaves that folder out): every raw
reading, with its time, aperture, color temperature and gains, is in `session.json`. The latest
correction is also kept as `sessions/diffuser_correction.json`. `NZAP_DIR` puts sessions somewhere else. A later sweep in a new session uses it if
that session has no baselines of its own.

Addresses, if yours differ: `NZAP_JVC` (projector, default 10.0.0.208), `NZAP_PGEN` (PGenerator,
default 10.0.0.120), `NZAP_SPOTREAD`, `NZAP_CCSS`. `NZAP_SIM=1` runs everything against a simulated
projector and meter, for testing.
