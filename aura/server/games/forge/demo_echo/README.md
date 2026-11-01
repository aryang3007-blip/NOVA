# ECHO — time-loop puzzle prototype

One small room. Two pressure plates. One sealed door. You cannot stand on both
plates at once — but every reset leaves a translucent **echo** that repeats your
previous attempt, and an echo can hold a plate.

## Run it

Any static file server works; the game has no build step and no dependencies.

```
python -m http.server 8080
# open http://localhost:8080/
```

Inside NOVA, the Forge preview server serves it at `/forge/preview/<project>/`
and the Play button opens it full-page at `/forge/play/<project>/`.

## Controls

| Input | Action |
| --- | --- |
| W A S D | Move |
| Mouse | Look (click the canvas to capture the pointer) |
| Arrow keys | Turn / walk, for keyboard-only play |
| Space | Jump |
| E | Inspect the nearest plate or the door |
| R | Reset the room — your attempt stays as an echo |

## Win condition

Hold both plates at the same moment (stand on one, let an echo hold the other),
then walk through the door to the exit cell. Nothing in the room harms you, so
there is no failure state beyond a wasted attempt.

## Notes

- Rendered with a hand-written DDA raycaster on a single 2D canvas.
- Audio is synthesised at runtime with WebAudio; no asset files.
- No network, no storage, no external libraries.
