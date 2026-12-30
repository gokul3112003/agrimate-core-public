# Images

- `soil-plan.png`: full-page screenshot written by the browser test (`frontend/e2e/smoke.cjs`, step 8).
- `demo.gif`: 10 frames from `frontend/e2e/capture-demo.cjs`, with the stack running and demo sign-in on.

Rebuild the GIF (frame durations come from the file names):

```bash
node frontend/e2e/capture-demo.cjs /tmp/frames
cd /tmp/frames && : > list.txt
for f in f*.png; do d=${f#*_}; echo "file '$PWD/$f'" >> list.txt; echo "duration $(awk "BEGIN{print ${d%.png}/1000}")" >> list.txt; done
echo "file '$PWD/$f'" >> list.txt
ffmpeg -f concat -safe 0 -i list.txt -loop 0 \
  -vf "fps=10,scale=412:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=128:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4" \
  demo.gif
```

All card images are synthetic. Never put a real farmer's card here.
