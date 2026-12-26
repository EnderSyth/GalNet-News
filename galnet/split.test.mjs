import {test} from 'node:test'
import assert from 'node:assert/strict'

// Just enough of a browser: one window that the test can make narrow, and one line between two sections.
const queries = []
globalThis.matchMedia = media => {
  const query = {media, matches: false, addEventListener: (_, listener) => { query.listener = listener }}
  queries.push(query)
  return query
}
const store = {'galnet.layout': JSON.stringify({wide: {side: 40, chart: 'red', latest: 250}, tall: {panel: 30}})}
globalThis.localStorage = {getItem: key => store[key] ?? null, setItem: (key, value) => { store[key] = value }}
const style = {}
globalThis.document = {documentElement: {style: {
  setProperty: (name, value) => { style[name] = value }, removeProperty: name => { delete style[name] }}}}
const {placeReports, splitters, share} = await import('./split.mjs')
const [flat, narrow] = queries
function shape(isNarrow, isFlat = false) {
  narrow.matches = isNarrow
  flat.matches = isFlat
  for (const query of queries) query.listener()
}

const area = {getBoundingClientRect: () => ({left: 100, top: 50, width: 1000, height: 500})}
test('news lists go below the map on desktop and release the expanded phone row on rotation', () => {
  const box = () => ({append(child) { child.parentElement = this }, contains(child) { return child.parentElement === this }})
  const columns = box(), news = box(), details = box(), nodes = {front: box(), reports: box(), rests: box()}
  const place = front => placeReports(id => nodes[id], details, columns, front)
  news.append(nodes.front)
  news.append(nodes.reports)
  columns.append(details)
  details.append(nodes.rests)
  shape(false)
  assert.equal(place(false), false)
  assert.equal(nodes.reports.parentElement, nodes.rests)
  assert.equal(nodes.reports.hidden, false)
  assert.equal(nodes.front.hidden, false)
  shape(true)
  assert.equal(place(false), true)
  assert.equal(nodes.reports.parentElement, news)
  nodes.reports.append(details)
  shape(false)
  assert.equal(place(false), false)
  assert.equal(details.parentElement, columns)
  assert.equal(nodes.reports.parentElement, nodes.rests)
  place(true)
  assert.equal(nodes.reports.hidden, true)
  assert.equal(nodes.front.hidden, false)
})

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
  assert.deepEqual(style, {'--size-side': '40.00%'})
  shape(true)
  assert.deepEqual(style, {'--size-panel': '30.00%'})
  shape(false)
  assert.deepEqual(style, {'--size-side': '40.00%'})
  assert.deepEqual([0, 100, NaN, null, '40'].map(share), [null, null, null, null, null])
})

test('dragging moves the line with the pointer and saves the size that fits', () => {
  const side = line({size: 'side', column: 'wide', label: 'Details'})
  assert.equal(side.attributes.role, 'separator')
  side.onpointerdown({button: 0, clientX: 503, clientY: 0, pointerId: 1})
  side.onpointermove({clientX: 603, clientY: 400})
  assert.equal(style['--size-side'], '50.00%')
  side.onpointermove({clientX: 1090, clientY: 400})
  side.onlostpointercapture()
  assert.equal(JSON.parse(store['galnet.layout']).wide.side, 80)
  assert.equal(side.onpointermove, null)
})

test('a click alone keeps the automatic size', () => {
  const panel = line({size: 'panel', column: 'flat', label: 'Details'})
  panel.onpointerdown({button: 0, clientX: 0, clientY: 300, pointerId: 1})
  panel.onlostpointercapture()
  assert.equal(style['--size-panel'], undefined)
})

test('lines measured from the end, arrow keys and reset', () => {
  const chart = line({size: 'chart', label: 'Map'}, true)
  chart.onkeydown({key: 'ArrowUp', preventDefault() {}})
  assert.equal(style['--size-chart'], '53.20%')
  assert.equal(JSON.parse(store['galnet.layout']).wide.chart.toFixed(1), '53.2')
  chart.ondblclick()
  assert.equal(style['--size-chart'], undefined)
})

test('a line turns when its sections move side by side', () => {
  const panel = line({size: 'panel', column: 'flat', label: 'Details'})
  assert.equal(panel.classList.contains('column'), false)
  shape(true, true)
  assert.equal(panel.classList.contains('column'), true)
  panel.onpointerdown({button: 0, clientX: 600, clientY: 0, pointerId: 1})
  panel.onpointermove({clientX: 500, clientY: 400})
  assert.equal(style['--size-panel'], '40.00%')
  shape(false)
})
