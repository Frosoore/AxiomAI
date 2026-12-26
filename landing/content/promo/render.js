// Draws assets/axiom.gif and landing/assets/axiom.{gif,mp4} from animation.html. Needs Playwright and ffmpeg:
//   node landing/content/promo/render.js /tmp/frames
//   ffmpeg -framerate 12.5 -i /tmp/frames/%04d.png -vf "split[a][b];[a]palettegen=max_colors=96:stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle" axiom.gif
//   ffmpeg -framerate 12.5 -i /tmp/frames/%04d.png -c:v libx264 -pix_fmt yuv420p -crf 20 -movflags +faststart axiom.mp4
// The page draws any instant with draw(seconds): change its texts or its timing there.
const { chromium } = require('playwright');
const fs = require('fs');
const FPS = 12.5, WORKERS = 4, out = process.argv[2];

(async () => {
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch();
  await Promise.all([...Array(WORKERS)].map(async (_, worker) => {
    const page = await browser.newPage({ viewport: { width: 800, height: 480 } });
    await page.goto('file://' + __dirname + '/animation.html');
    await page.evaluate(() => document.fonts.ready);
    const frames = Math.round((await page.evaluate(() => DUR)) * FPS);
    for (let i = worker; i < frames; i += WORKERS) {
      await page.evaluate(t => draw(t), i / FPS);
      await page.screenshot({ path: `${out}/${String(i).padStart(4, '0')}.png` });
    }
  }));
  await browser.close();
})();
