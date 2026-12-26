// Lines over game time: a small one beside a total, and a larger one with exact values in the profiles.
// Both start at zero, because surveys and stock readings jitter. A cut-off scale would blow that up into news.
import {clock} from './feed.mjs'

// The server sends one time axis for all factions. A point without a value breaks the line.
export const points = (trend, id) => trend?.values[id] ? trend.times.map((time, i) => [time, trend.values[id][i]]) : []
export const known = list => list.filter(([, value]) => value != null)

export function runs(list) {
  const found = [[]]
  for (const point of list) point[1] == null ? found.push([]) : found.at(-1).push(point)
  return found.filter(run => run.length)
}

// The next round number, so that the scale reads well.
export function ceiling(value) {
  if (!(value > 0)) return 1
  const unit = 10 ** Math.floor(Math.log10(value))
  return [1, 1.5, 2, 3, 4, 5, 6, 8, 10].find(step => step * unit >= value) * unit
}

export function nearest(list, time) {
  let best = -1
  list.forEach(([t], i) => { if (best < 0 || Math.abs(t - time) < Math.abs(list[best][0] - time)) best = i })
  return best
}

// Path data in a box of 100 by 100. A lone reading becomes a dot, because the line has round ends.
export function paths(list, [start, end], top) {
  const at = ([time, value]) => [(100 * (time - start) / (end - start)).toFixed(2), (100 - 100 * value / top).toFixed(2)]
  const all = runs(list).map(run => run.map(at))
  return {line: all.map(run => 'M' + run.map(p => p.join(' ')).join('L') + (run.length < 2 ? 'h.01' : '')).join(''),
    area: all.filter(run => run.length > 1).map(run => 'M' + run[0][0] + ' 100L' + run.map(p => p.join(' ')).join('L') + 'L' + run.at(-1)[0] + ' 100Z').join('')}
}

function shape({draw}, list, range, top, tint) {
  const {line, area} = paths(list, range, top)
  return draw('svg', {viewBox: '0 0 100 100', preserveAspectRatio: 'none', 'aria-hidden': 'true'},
    draw('path', {d: area, fill: tint, 'fill-opacity': .12}),
    draw('path', {d: line, fill: 'none', stroke: tint, 'vector-effect': 'non-scaling-stroke', 'stroke-linecap': 'round', 'stroke-linejoin': 'round'}))
}

export function spark(tools, trend, id, range, tint) {
  const list = points(trend, id), seen = known(list)
  if (seen.length < 2) return null
  const node = tools.el('span', 'spark', shape(tools, list, range, Math.max(1, ...seen.map(([, value]) => value)), tint))
  node.title = 'From zero to its own highest value since ' + clock(seen[0][0])
  return node
}

// Only one value shows at a time. Keep it while the page around the pointer refreshes.
let held = null

export function chart(tools, {trend, id, range, tint, name, format, missing}) {
  const {el} = tools, list = points(trend, id), seen = known(list)
  if (seen.length < 2) return null
  const [start, end] = range, top = ceiling(Math.max(...seen.map(([, value]) => value))), key = 'trend/' + name + '/' + id
  const hair = el('i', 'hair'), dot = el('i', 'dot'), tip = el('span', 'tip')
  const plot = el('div', 'plot', shape(tools, list, range, top, tint), hair, dot, tip)
  dot.style.background = tint
  const text = i => list[i][1] == null ? missing : format(list[i][1])
  let at = -1
  function show(i) {
    at = i
    held = i < 0 ? null : {key, time: list[i][0]}
    for (const node of [hair, dot, tip]) node.hidden = i < 0
    plot.setAttribute('aria-valuenow', i < 0 ? list.length - 1 : i)
    plot.setAttribute('aria-valuetext', (i < 0 ? [list.at(-1)[0], text(list.length - 1)] : [list[i][0], text(i)]).map((v, n) => n ? v : clock(v)).join(', '))
    if (i < 0) return
    const x = 100 * (list[i][0] - start) / (end - start), value = list[i][1]
    hair.style.left = dot.style.left = x + '%'
    dot.hidden = value == null
    if (value != null) dot.style.top = 100 - 100 * value / top + '%'
    tip.replaceChildren(el('b', '', text(i)), ' ' + clock(list[i][0]))
    // Keep the text inside the chart.
    tip.style.left = x + '%'
    tip.style.translate = -x + '% 0'
  }
  const point = event => {
    const box = plot.getBoundingClientRect()
    show(nearest(list, start + (end - start) * (event.clientX - box.left) / box.width))
  }
  plot.onpointermove = plot.onpointerdown = point
  plot.onpointerleave = event => { if (event.pointerType !== 'touch') show(-1) }
  plot.onblur = () => show(-1)
  plot.onkeydown = event => {
    const step = {ArrowLeft: -1, ArrowRight: 1, Home: -list.length, End: list.length}[event.key]
    if (!step) return
    event.preventDefault()
    show(Math.max(0, Math.min(list.length - 1, (at < 0 ? list.length - 1 : at) + (at < 0 && step < 0 ? 0 : step))))
  }
  plot.tabIndex = 0
  plot.dataset.key = key
  for (const [attribute, value] of Object.entries({role: 'slider', 'aria-label': name + ' over time', 'aria-valuemin': 0, 'aria-valuemax': list.length - 1})) plot.setAttribute(attribute, value)
  show(held?.key === key ? nearest(list, held.time) : -1)
  const node = el('figure', 'trend', el('figcaption', '', name), el('div', 'scale', el('span', '', format(top)), el('span', '', format(top / 2)), el('span', '', '0')), plot,
    el('div', 'span', el('time', '', clock(start)), el('time', '', clock(end))))
  return node
}

// The chart, with a note on where its line begins and why it can have gaps.
export function history(tools, options, gaps) {
  const node = chart(tools, options)
  if (!node) return []
  const readings = points(options.trend, options.id), first = known(readings)[0][0], notes = []
  if (first > options.range[0] + 900) notes.push('Comparable readings start at ' + clock(first) + '.')
  if (readings.some(([t, v]) => t > first && v == null)) notes.push(gaps)
  return notes.length ? [node, tools.el('p', 'fine', notes.join(' '))] : [node]
}
