import {continueRender, delayRender, staticFile} from 'remotion';
import {FONT} from './theme';

// The font file is copied from the class 2 reel template (see README, set up step 2), so every
// laptop draws the same letters and the render never waits for the internet.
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
    .catch((err: Error) => {
      // A missing font must stop the render, not fall back to a different face.
      throw new Error(`public/fonts/Inter-ExtraBold.ttf did not load (${err.message}). Copy it from the reel template.`);
    });
};
