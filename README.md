# HFLinkSim

End-to-end HF link prediction: AntennaCalc antennas + ITU-R P.533 + BoM Space Weather Services T index.

![The HFLinkSim window](docs/screenshot.png)

## Download (Windows)

Get `HFLinkSim-win64.zip` from [Releases](https://github.com/lrizio/HFLinkSim/releases), unzip it anywhere and run
`HFLinkSim.exe`. Nothing else to install. The program is not code-signed, so Windows may warn on the first run
(More info > Run anyway). Instructions: [user guide](docs/HFLinkSim_User_Guide.pdf).

## Run from source

Clone [AntennaCalc](https://github.com/lrizio/AntennaCalc) into a folder next to this one, `pip install -r
requirements.txt`, and build the propagation engine (see Engine below).

```
py -3.14 main.py                 # the window
py -3.14 -m hflinksim examples/melbourne_perth.json --csv out/result.csv
py -3.14 -m unittest discover -s tests
py -3.14 build_exe.py            # build/HFLinkSim/HFLinkSim.exe and a zip (needs PyInstaller)
```

The window opens with the Melbourne-Perth example. Set the stations, month and bands, press CALCULATE, then
hover over the band-by-hour grid for details. OPEN / SAVE use the link file format below, so the same file
works on the command line. CSV exports every band and hour.

Needs PySide6 and timezonefinder for the window, plus the sibling folder `../AntennaCalc` and Python with numpy and scipy (3.13 or 3.14 here; 3.15 lacks scipy).

## Placing stations and local time

PICK ON MAP in a station panel enlarges the map: click to place the station (wheel zooms, drag moves, Esc or
right-click cancels). A move of more than 50 km replaces the station name with its coordinates. The coastlines
are coarse (1:110m); type the latitude and longitude for an exact site.

Show times in (LINK box) sets the grid, hover text, map caption, CSV and PDF to local time at station A or B,
this computer's time, or UTC. The zone comes from the station position (`pip install timezonefinder`;
without it, whole hours from the longitude) and daylight saving is taken for the middle of the chosen month.
The command line and the link files stay in UTC.

## Ray path

RAY PATH traces the predicted path between the stations on a 3D globe, with a side view underneath. Choose the
direction, band (or the best band) and time of day; PLAY steps through the day. Drag to turn and tilt, wheel to
zoom, double-click to reset. Hops, layer, take-off angle and reflection height are P.533's dominant mode; the
curve between them is illustrative and heights are exaggerated. A dashed ray means the link is unlikely at that
hour, or (on paths over about 7000 km) that P.533 gives no single mode and a typical geometry is drawn.
The ray fades as it travels, ending at a level set by the predicted received signal (how it dims along the
way is illustrative). Each station is labelled with the signal it receives from the other, in dBm and
S-units.

## Designing the antennas

ANTENNA A and ANTENNA B (or DESIGN ANTENNA in a station panel) are AntennaCalc itself, running inside
HFLinkSim: every antenna type, the feed system, DESIGN, optimise, the plots and the Wire Editor. Whatever a
page shows is that station's antenna; going back to LINK recalculates if it changed. Without DESIGN the link
tunes the antenna itself (target gain and optimise need DESIGN). Antennas without a wire model are refused.
Saved link files carry the whole design; File > Save design on a page writes a normal .antcalc.

## Comparing antennas

CALCULATE, press KEEP AS REFERENCE, change anything (antenna, height, coax, power, mode), CALCULATE again and
press CHANGE: the grid shows the signal-to-noise difference in dB, blue better and red worse.

## Current conditions

CHECK CONDITIONS reads the latest K, A and Dst indices, magnetic alerts and warnings and aurora notices from
Space Weather Services (Australian region). It needs a free key: register at
https://sws-data.sws.bom.gov.au/register, then press API KEY and paste it. The key is kept in
`data/sws_api_key.txt` (the exe: `%LOCALAPPDATA%\HFLinkSim`), or set `SWS_API_KEY`. Conditions are advice only and do not
change the predictions.

## PDF report

PDF writes the stations, map, antenna losses and the reliability and signal-to-noise grids for both
directions, plus current conditions and the comparison when you have them.

## Link file

`date` ("YYYY-MM"), `mode` (SSB, CW, FT8), `path` (short, long), optional `bands` (e.g. ["40m","20m"]),
and stations `a` and `b`:

| key | meaning |
| --- | --- |
| `name`, `lat`, `lon` | decimal degrees, south and west negative |
| `power_w` | transmit power, default 100 |
| `noise` | CITY, RESIDENTIAL, RURAL, QUIETRURAL, QUIET, NOISY |
| `noise_figure_db` | receiver noise figure, default 10 |
| `bearing` | heading of the antenna's main lobe; omit to aim at the other station |
| `antenna` | `"same"` (station b), `{"antcalc": "file.antcalc"}`, or settings below |

Antenna settings: `type` (AntennaCalc key such as dipole), `design_mhz`, `height`, `ground` (AntennaCalc
label), `params`, `coax_key`, `coax_len`, `ratio`, `tuner` (none, rig3, rig10, wide), `feeder_key`,
`feeder_len`, `balun_loss_db`. An `.antcalc` path is relative to the link file.

## How the numbers are made

* The antenna is tuned once at `design_mhz`; the same dimensions are then solved on every band.
* Transmit: antenna gain minus feeder, balun, coax and tuner loss. Without a tuner (or out of its range)
  the reflected power at the radio is also lost.
* Receive: P.533 gets the directivity. Antenna efficiency and feed losses are applied together with the
  receiver noise figure, so loss only hurts where external noise no longer dominates. This is our
  addition to P.533, not part of the Recommendation.
* Reliability: ITU-R P.842 formula (as in P.533), recalculated from the adjusted signal-to-noise ratio.
* Required SNR: SSB 4 dB in 2.4 kHz, CW -3 dB in 500 Hz, FT8 -21 dB in 2.5 kHz (`MODES` in `link.py`).
* T index: `data/TIndices.txt`, downloaded on first use; `--update-tindex` refreshes it.
* Results are monthly medians, not the state of the band at a given minute.

## Limits

* Antennas without a wire model in AntennaCalc (e.g. magnetic loop) are rejected.
* Coax common-mode current is not modelled.

## Credits

Coastlines: Natural Earth 1:110m (public domain). Theme and widgets: the HamProjects family look (from FreeHamSoft). See [THIRD_PARTY.md](THIRD_PARTY.md) for everything in the download and its terms.

## Engine

`third_party/ITU-R-HF` is a clone of https://github.com/ITU-R-Study-Group-3/ITU-R-HF (about 700 MB,
commit 8201759). Build `ITURHFProp/Win32/Combined/Combined.sln` with MSBuild
(`/p:Configuration=Release /p:Platform=x64 /p:PlatformToolset=v145`), then copy from `x64/Release` to
`engine/`: `ITURHFProp_x64.exe` -> `ITURHFProp.exe`, `P533_x64.dll` -> `P533.dll`,
`P372_x64.dll` -> `P372.dll`. ITU's code has its own terms (end of its README); read them before
shipping it in a release.
