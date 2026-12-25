import {test} from 'node:test'
import assert from 'node:assert/strict'

// Just enough of a browser: one window that the test can make narrow, and one line between two sections.
const queries = []
globalThis.matchMedia = media => {
  const query = {media, matches: false, addEventListener: (_, listener) => { query.listener = listener }}
  queries.push(query)
  return query
}
const store = {'galnet.layout': JSON.stringify({wide: {news: 40, band: 'red', you: 250}, tall: {lead: 30}})}
globalThis.localStorage = {getItem: key => store[key] ?? null, setItem: (key, value) => { store[key] = value }}
const style = {}
globalThis.document = {documentElement: {style: {
  setProperty: (name, value) => { style[name] = value }, removeProperty: name => { delete style[name] }}}}
const {splitters, share} = await import('./split.mjs')
const [flat, narrow] = queries
function shape(isNarrow, isFlat = false) {
  narrow.matches = isNarrow
  flat.matches = isFlat
  for (const query of queries) query.listener()
}

const area = {getBoundingClientRect: () => ({left: 100, top: 50, width: 1000, height: 500})}
function line(dataset, end = false) {
  const names = new Set()
  const node = {dataset, parentElement: area, attributes: {}, hasAttribute: name => end && name === 'data-end',
    setAttribute: (name, value) => { node.attributes[name] = value }, setPointerCapture() {},
    classList: {add: n => names.add(n), remove: n => names.delete(n), contains: n => names.has(n),
      toggle: (n, on) => on ? names.add(n) : names.delete(n)},
    // The page puts the line at the size it was given, within limits. 80% stands for such a limit.
    getBoundingClientRect: () => {
      const size = Math.min(80, parseFloat(style['--size-' + dataset.size] ?? 50)) / 100
      const at = end ? 1 - size : size
      return {left: 100 + 1000 * at, top: 50 + 500 * at}
    }}
  splitters({querySelectorAll: () => [node]})
  return node
}

test('saved sizes apply to their own window shape and bad ones are ignored', () => {
  assert.deepEqual(style, {'--size-news': '40.00%'})
  shape(true)
  assert.deepEqual(style, {'--size-lead': '30.00%'})
  shape(false)
  assert.deepEqual(style, {'--size-news': '40.00%'})
  assert.deepEqual([0, 100, NaN, null, '40'].map(share), [null, null, null, null, null])
})

test('dragging moves the line with the pointer and saves the size that fits', () => {
  const news = line({size: 'news', column: 'wide', label: 'News'})
  assert.equal(news.attributes.role, 'separator')
  news.onpointerdown({button: 0, clientX: 503, clientY: 0, pointerId: 1})
  news.onpointermove({clientX: 603, clientY: 400})
  assert.equal(style['--size-news'], '50.00%')
  news.onpointermove({clientX: 1090, clientY: 400})
  news.onlostpointercapture()
  assert.equal(JSON.parse(store['galnet.layout']).wide.news, 80)
  assert.equal(news.onpointermove, null)
})

test('a click alone keeps the automatic size', () => {
  const lead = line({size: 'lead', column: 'flat', label: 'Story'})
  lead.onpointerdown({button: 0, clientX: 0, clientY: 300, pointerId: 1})
  lead.onlostpointercapture()
  assert.equal(style['--size-lead'], undefined)
})

test('lines measured from the end, arrow keys and reset', () => {
  const band = line({size: 'band', label: 'Relations'}, true)
  band.onkeydown({key: 'ArrowUp', preventDefault() {}})
  assert.equal(style['--size-band'], '53.20%')
  assert.equal(JSON.parse(store['galnet.layout']).wide.band.toFixed(1), '53.2')
  band.ondblclick()
  assert.equal(style['--size-band'], undefined)
})

test('a line turns when its sections move side by side', () => {
  const lead = line({size: 'lead', column: 'flat', label: 'Story'})
  assert.equal(lead.classList.contains('column'), false)
  shape(true, true)
  assert.equal(lead.classList.contains('column'), true)
  lead.onpointerdown({button: 0, clientX: 600, clientY: 0, pointerId: 1})
  lead.onpointermove({clientX: 500, clientY: 400})
  assert.equal(style['--size-lead'], '40.00%')
  shape(false)
})
