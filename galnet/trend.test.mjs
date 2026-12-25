import test from 'node:test'
import assert from 'node:assert/strict'
import {ceiling, chart, known, nearest, paths, points, runs, spark} from './trend.mjs'

test('a missing reading breaks the line and is never drawn as zero', () => {
  const list = points({times: [0, 300, 600, 900], values: {argon: [4, null, 0, 2]}}, 'argon')
  assert.deepEqual(runs(list), [[[0, 4]], [[600, 0], [900, 2]]])
  assert.equal(known(list).length, 3)
  const {line, area} = paths(list, [0, 1000], 4)
  // The lone reading is a dot. Zero sits on the base line.
  assert.equal(line, 'M0.00 0.00h.01M60.00 100.00L90.00 50.00')
  assert.equal(area, 'M60.00 100L60.00 100.00L90.00 50.00L90.00 100Z')
  assert.deepEqual(points({times: [0], values: {}}, 'argon'), [])
  assert.deepEqual(points(null, 'argon'), [])
})

test('the scale starts at zero and ends at a round number', () => {
  assert.deepEqual([0, 7, 120, 270, 5819, 42e6].map(ceiling), [1, 8, 150, 300, 6000, 5e7])
})

test('the pointer picks the closest reading, also in a gap', () => {
  assert.equal(nearest([[0, 1], [300, null], [600, 2]], 320), 1)
  assert.equal(nearest([[0, 1], [300, null], [600, 2]], 9000), 2)
})

const el = (tag, cls, ...children) => ({tag, className: cls ?? '', children: children.flat(), dataset: {}, style: {}, attributes: {},
  setAttribute(key, value) {this.attributes[key] = value}, replaceChildren(...items) {this.children = items}, getBoundingClientRect: () => ({left: 0, width: 100})})
const tools = {el, draw: (tag, attributes, ...children) => Object.assign(el(tag, '', ...children), {attributes})}
const trend = {times: [0, 300, 600], values: {argon: [120, null, 90], xenon: [null, null, 5]}}
const options = {trend, id: 'argon', range: [0, 600], tint: 'blue', name: 'Combat ships', format: String, missing: 'No comparable survey'}

test('keys and pointer read exact values, and a gap says so', () => {
  const plot = chart(tools, options).children.find(n => n.className === 'plot'), read = () => plot.attributes['aria-valuetext']
  const press = key => plot.onkeydown({key, preventDefault() {}})
  assert.equal(read(), '00:10, 90')
  press('ArrowLeft')
  assert.equal(read(), '00:10, 90')
  press('ArrowLeft')
  assert.equal(read(), '00:05, No comparable survey')
  press('Home')
  assert.equal(read(), '00:00, 120')
  plot.onpointermove({clientX: 55})
  assert.equal(read(), '00:05, No comparable survey')
  // A refresh of the page keeps the open value until the pointer leaves.
  const next = chart(tools, options).children.find(n => n.className === 'plot')
  assert.equal(next.attributes['aria-valuetext'], '00:05, No comparable survey')
  next.onpointerleave({pointerType: 'mouse'})
  assert.equal(chart(tools, options).children.find(n => n.className === 'plot').attributes['aria-valuetext'], '00:10, 90')
})

test('one reading is not a trend', () => {
  assert.equal(spark(tools, trend, 'xenon', [0, 600], 'red'), null)
  assert.equal(chart(tools, {...options, id: 'xenon'}), null)
  assert.equal(spark(tools, null, 'argon', [0, 600], 'blue'), null)
  assert.match(spark(tools, trend, 'argon', [0, 600], 'blue').title, /From zero/)
})
