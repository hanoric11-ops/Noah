# Noah — Aurora (default `android` avatar)

The 3D avatar is an original model based on the front-view design in `assets/aurora/companion.png`. The source only shows one side; the back, seams and connector details are modeled interpretations. Scene lighting, scale and the lack of a painted background mean its live render is not pixel-identical to the illustration.

- Model: `noah/ui/web3d/models/aurora-companion.glb`, distributed under the repository license.
- Rebuild the model from any directory with `python scripts/build_aurora_avatar.py` (standard library only). Use `--output` to generate a copy elsewhere. The GLB contains indexed surfaces and 12 rigid-body animation clips. The visor tint, soft emissive eyes and star halo are generated mathematically; the reference image is not embedded. The display is a shallow curved surface inset into the ceramic rim. Its eyes have no geometry extending past the glass.
- The `android` style key stays the same so existing profiles using the default robot pick up the model without migration. VRM and imported GLB models are not changed. `robot-expressive.glb` remains bundled for legacy use under its original CC0 terms.
- Web3D drives gaze and animates a single continuous arc per eye directly on the visor, without texture warping or exposing two poses in one frame, lights the chest star with speech amplitude and adds soft case shadows and a violet/peach light rig; no human facial or leg bones are simulated. The static PNG is a render of this model and is used where only a portrait is available.

## Visual review

Run `python scripts/preview_aurora_avatar.py` from the checkout and open
`http://127.0.0.1:4183/`. The review compares the original illustration with the
live model, offers front, three-quarter, side and rear views, and exercises gesture,
visor and chest-light behavior. The blink control plays a slow, single blink
without switching the idle pose to sleep; use Sleep for the separate resting
pose. No audio or microphone is required for the
speech-light check. Files are served without browser caching. Use
`--host 0.0.0.0` only when the review needs to be reachable from a preview proxy.
Use the mouse, a horizontal touch drag, or arrow keys on the focused canvas
to inspect other angles. Pause freezes the displayed pose; Download Frame
saves a transparent WebP or PNG.

Aurora's short sleep clip holds its last pose instead of looping. The viewer
uses one animation-frame callback chain even when pause and capture mode are
toggled together. Aurora's mixer advances with bounded elapsed time, while
procedural input smoothing retains its shorter step. Only the major opaque
forms cast into the Aurora shadow map; the fine trim remains rendered in color.

The review's **Рендеринг** panel reports measured preview FPS and actual
framebuffer dimensions. The renderer caps the drawing buffer at 1.5 million
pixels without changing CSS sizing, suspends its animation callback while the
page is hidden, and reuses a valid paused frame when exporting screenshots.
The gesture tempo selector changes the duration of the authored clip itself,
including when a gesture is restarted. Repeated exports of the same valid
frame also reuse the encoded image until the next redraw.

Sleep uses the same frame policy for GLB and VRM avatars. Falling asleep and
waking briefly use the active render cadence, while settled breathing targets
roughly 30 FPS on a 60 Hz display. The scheduler does not run automatic idle
gestures or blink cycles during sleep. Qt's manual frame-capture mode continues
to use its host timer.
