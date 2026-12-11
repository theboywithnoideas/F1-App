# Credits

## Race Mode 3D car models

The 2026 team cars in `static/cars/` are by **Dave Love** on Sketchfab, licensed under
[Creative Commons Attribution 4.0](http://creativecommons.org/licenses/by/4.0/):

| Car | Source |
|---|---|
| 2026 Red Bull RB22 | https://skfb.ly/pOvxI |
| 2026 Audi R26 | https://skfb.ly/pOvCu |
| 2026 Ferrari SF-26 | https://skfb.ly/pOxLv |
| 2026 Cadillac MAC-26 | https://skfb.ly/pOxLy |
| 2026 McLaren MCL40 | https://skfb.ly/pOxLx |
| 2026 Aston Martin AMR26 | https://skfb.ly/pOxLz |
| 2026 Mercedes W17 *(credited for when it's added)* | https://skfb.ly/pOxLu |

**Changes made:** rescaled and re-oriented, the mesh simplified from ~270k to ~40k triangles,
textures reduced to 512 px JPEG, and the model split into body, front wing, rear wing and four wheels
(see `scripts/optimize_car_model.py`).

The generic car used for other teams and seasons (`src/static/f1car.glb`) was built for this project
by `scripts/build_car_model.py`.

## Race Mode circuit models

`static/tracks/silverstone.glb` is based on ["Silverstone Circuit 2024 layout"](https://skfb.ly/pLNJP) by
**Dave Love** on Sketchfab, licensed under
[Creative Commons Attribution 4.0](http://creativecommons.org/licenses/by/4.0/).

**Changes made:** trackside clutter removed (tractors, TV gear, marshals, flags), heavy parts simplified
(~1.2M → ~345k faces), Draco-compressed with WebP textures, and a surface map baked from it
(`silverstone.surface.json`: tarmac / kerb / grass / gravel / barrier and ground height) – see
`scripts/optimize_track_model.py`.

`static/tracks/layouts.json` (used for a free drive when a session has no timing data) is built from
OpenF1 GPS traces by `scripts/build_track_layouts.py`.

## Race Mode engine sound

`src/static/engine_loop.wav` is a 1.3 s loop cut from "F1 racing car sound" by **wings_of_freedom** on
Pixabay (Pixabay Content License), via `scripts/make_engine_loop.py`.

## Data

FastF1, Jolpica-F1, OpenF1, Open-Meteo, Wikipedia and the news feeds listed in the README.
Unofficial fan project, not associated with Formula 1, the FIA or any team.
