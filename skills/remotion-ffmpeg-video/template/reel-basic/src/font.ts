import {continueRender, delayRender, staticFile} from 'remotion';

// The font ships with the template (public/fonts, SIL Open Font License), so every laptop
// draws the same letters and the render never waits for the internet.
export const FONT = 'InterReel';

let loaded = false;
export const loadFont = () => {
  if (loaded || typeof document === 'undefined') return;
  loaded = true;
  const handle = delayRender('Loading the Inter font');
  const face = new FontFace(FONT, `url(${staticFile('fonts/Inter-ExtraBold.ttf')}) format('truetype')`, {weight: '800'});
  face
    .load()
    .then(() => {
      document.fonts.add(face);
      continueRender(handle);
    })
    .catch((err) => {
      // A missing font must stop the render, not fall back to a different face.
      throw err;
    });
};
