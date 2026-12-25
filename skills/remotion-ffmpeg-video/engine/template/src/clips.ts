import {staticFile} from 'remotion';

/** Path of a prepared extra clip inside public/clips. */
export const clipSrc = (clip?: string): string => {
  if (!clip) return '';
  if (clip.startsWith('clips/')) return staticFile(clip);
  return staticFile(clip.endsWith('.mp4') ? `clips/${clip}` : `clips/${clip}.mp4`);
};
