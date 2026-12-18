// Tests for src/rules.mjs:  node --test scripts/test-rules.mjs   (no packages needed)
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {captionPages, checkEdit} from '../src/rules.mjs';

const example = () => JSON.parse(readFileSync(new URL('../edit.example.json', import.meta.url), 'utf8'));
const withShots = (edit, fn) => ({...edit, shots: fn(edit.shots.map((s) => ({...s})))});
const has = (errors, text) => assert.ok(errors.some((e) => e.includes(text)), `expected "${text}" in:\n${errors.join('\n')}`);

test('the shipped example passes every rule', () => {
  assert.deepEqual(checkEdit(example()).errors, []);
});

test('a gap between shots is refused (a black frame)', () => {
  const e = withShots(example(), (s) => {
    s[1].from += 0.2;
    return s;
  });
  has(checkEdit(e).errors, 'No gaps');
});

test('a still picture in a box is refused', () => {
  const e = withShots(example(), (s) => s.map((x) => (x.type === 'pip' ? {...x, clip: 'clips/photo.jpg'} : x)));
  has(checkEdit(e).errors, 'still picture');
});

test('an empty letterbox box is refused', () => {
  const e = withShots(example(), (s) => s.map((x) => (x.type === 'letterbox' ? {...x, bottom: {}} : x)));
  has(checkEdit(e).errors, 'Never an empty box');
});

test('a card outside the safe area or over the face is refused', () => {
  has(checkEdit({...example(), cards: [{from: 1, to: 2, top: 200, lines: ['x']}]}).errors, 'safe area');
  has(checkEdit({...example(), cards: [{from: 1, to: 2, top: 700, lines: ['x']}]}).errors, 'eyes or mouth');
});

test('a late hook and a short ending are refused', () => {
  const e = example();
  has(checkEdit({...e, words: [{text: 'Late', start: 2, end: 2.4}, ...e.words.slice(1)]}).errors, 'hook');
  const last = e.words[e.words.length - 1];
  has(checkEdit({...e, words: [...e.words.slice(0, -1), {...last, end: 31.2}]}).errors, 'after the last word');
});

test('a long shot with nothing changing is refused, and fewer than 3 effect kinds', () => {
  const long = withShots(example(), (s) => {
    s[0] = {...s[0], to: 3.6, zoom: [1.1, 1.1]};
    return s.filter((_, i) => i !== 1);
  });
  has(checkEdit(long).errors, 'nothing changing');
  const few = withShots(example(), (s) => s.map((x) => (x.type === 'wipe' || x.type === 'pip' ? {...x, type: 'talk', zoom: [1, 1.04]} : x)));
  has(checkEdit(few).errors, 'kind(s)');
});

test('caption pages hold 2 to 4 words, break after punctuation, and stay until their words end', () => {
  const w = (text, start) => ({text, start, end: start + 0.3});
  const pages = captionPages([w('One', 0), w('two', 0.4), w('three.', 0.8), w('Four', 1.2), w('five', 1.6), w('six', 2), w('seven', 2.4), w('eight', 2.8)], 10);
  assert.deepEqual(pages.map((p) => p.words.map((x) => x.text).join(' ')), ['One two three.', 'Four five six seven', 'eight']);
  for (const p of pages) assert.ok(p.end >= p.words[p.words.length - 1].end);
  const merged = captionPages([w('Hello', 0), w('there', 0.4), w('friend', 0.8)], 10);
  assert.equal(merged.length, 1);
});
