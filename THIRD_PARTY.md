# Third-party software and data

The MIT licence in `LICENSE` covers HFLinkSim's own code. The Windows download also contains the items below,
each under its own terms.

## ITURHFProp, P533 and P372 (with their data files)

From https://github.com/ITU-R-Study-Group-3/ITU-R-HF (commit 8201759), built unmodified. Their notice:

> The ITURHFProp, P533 and P372 software has been developed collaboratively by participants in ITU-R
> Study Group 3. It may be used by implementers in their implementation of the Recommendation as well
> as in revisions of the specific original Recommendation and in other ITU Recommendations, free from
> any copyright assertions.
>
> The software is provided "as is" WITH NO WARRANTIES, EXPRESS OR IMPLIED,
> INCLUDING BUT NOT LIMITED TO, THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE
> AND NON-INFRINGEMENT OF INTELLECTUAL PROPERTY RIGHTS.
>
> The ITU shall not be held liable in any event for any damages whatsoever (including, without
> limitation, damages for loss of profits, business interruption, loss of information, or any other
> pecuniary loss) arising out of or related to use of the Software.
>
> (c) 2022 ITU-R Study Group 3

## Others

| item | licence |
| --- | --- |
| [AntennaCalc](https://github.com/lrizio/AntennaCalc) | MIT |
| Qt and PySide6 (dynamically linked, replaceable in `_internal`) | LGPL v3, https://www.qt.io/licensing |
| Python | PSF |
| NumPy, SciPy | BSD |
| timezonefinder | MIT |
| timezonefinder-data (time zone boundaries from OpenStreetMap) | ODbL |
| Coastlines: Natural Earth 1:110m | public domain |

The T index and current conditions are downloaded at run time from the Bureau of Meteorology's Space Weather
Services and are not part of this repository or the download.
