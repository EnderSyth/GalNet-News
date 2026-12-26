// The full map: every sector with its gates and highways, and whatever the player's own map shows inside.
// Layout comes from the game files, live objects from the GalNet News bridge and news from the newsroom.
import {fullName, shortName, plain, clock, kind, storyColor, sectorsOf, withoutIntel, span} from './feed.mjs'
import {openAtlas, fit, perKm, place, sectorAt, distance, discovered, isShip, describe, deployed, fleets, strength, search, territories,
  track, along, panKeys, zoomAt, scaleBar, SIZES, YOURS, currentSurvey, detailSector, mapIndex, territoryColor, contactColor} from './atlas.mjs'

const root = document.getElementById('mapView').shadowRoot
const $ = id => root.getElementById(id)
let active = false
function el(tag, cls, ...children) {
  const node = document.createElement(tag)
  if (cls) node.className = cls
  node.append(...children.filter(child => child != null))
  return node
}
const canvas = $('canvas'), ctx = canvas.getContext('2d')
const calm = matchMedia('(prefers-reduced-motion:reduce)')
const BG = [7, 11, 18], GATE = '#8595ac', ROAD = '#4db5ff', FONT = '"Saira Semi Condensed",Bahnschrift,"Segoe UI",sans-serif'
// Opaque blends keep links from showing through the sectors.
const mix = (tint, k) => 'rgb(' + [1, 3, 5].map((i, n) => Math.round(parseInt(tint.slice(i, i + 2), 16) * k + BG[n] * (1 - k))).join() + ')'
const REALMS = {pioneers: 'Pioneers', kaori: 'Quettanauts', player: 'Yours'}  // Short names that only work before a noun.
const tint = territoryColor

const LAYERS = {others: ['Other ships', true], stations: ['Stations', true], highways: ['Highways', true], reports: ['Reports', false],
  plans: ['Invasions', false], factions: ['Faction colors', false], hidden: ['Undiscovered', false]}
const show = Object.fromEntries(Object.entries(LAYERS).map(([key, [, on]]) => [key, on]))
try { Object.assign(show, JSON.parse(localStorage.getItem('galnet.map') ?? '{}')) } catch {}
let secret = false
try { secret = localStorage.getItem('galnet.hideIntel') === '1' } catch {}

let atlas = null, live = null, news = null, edition = null, seen = null, index = null
let view = {x: 0, y: 0, k: 1}, size = {w: 0, h: 0}, flight = null
let owners = {}, reports = {}, plans = [], paths = new Map(), lastSurvey = null
let art = null  // X4's own icons, once loaded.
let marks = []  // What was drawn, for the pointer.
let taken = []  // Boxes that already hold a name.
let hover = null, picked = null, following = false, keyed = false
try { keyed = localStorage.getItem('galnet.legend') === '1' } catch {}
// picked is {sector: id} or {object: id}. The object is looked up again on every reading.
const visible = id => show.hidden || !!seen?.sectors.has(id)
function object(id) {
  const item = index?.byId.get(id)
  return item && visible(item.sector) && atlas.byId.has(item.sector) ? item : null
}
const nameOf = s => visible(s.id) ? s.name : 'Undiscovered sector'
const ownerOf = s => owners[s.name]
function profileLink(id) {
  const link = el('a', '', fullName(id))
  link.href = '/#faction=' + encodeURIComponent(id)
  link.title = 'Open the profile of ' + fullName(id)
  return link
}

/* ---------- Camera ---------- */

const keys = panKeys()
const limits = () => ({min: Math.min(size.w / 520, size.h / 360), max: 1200})
const toScreen = ([x, y]) => [(x - view.x) * view.k, (y - view.y) * view.k]
const toWorld = (px, py) => [view.x + px / view.k, view.y + py / view.k]
const centered = (x, y, k) => ({k, x: x - size.w / 2 / k, y: y - size.h / 2 / k})
function wholeView() {
  const xs = atlas.sectors.map(s => s.x), ys = atlas.sectors.map(s => s.y)
  const x0 = Math.min(...xs) - 14, x1 = Math.max(...xs) + 14, y0 = Math.min(...ys) - 14, y1 = Math.max(...ys) + 14
  return centered((x0 + x1) / 2, (y0 + y1) / 2, Math.min(size.w / (x1 - x0), size.h / (y1 - y0)))
}
const sectorView = s => centered(s.x, s.y, Math.min(size.w, size.h * 1.1) / (s.r * 2.15))
function fly(to) {
  keys.clear()
  if (calm.matches || !size.w) { view = to; flight = null } else flight = {from: view, to, start: performance.now()}
  redraw()
}
function step(now) {
  if (!flight) return
  const t = Math.min(1, (now - flight.start) / 450), e = 1 - (1 - t) ** 3
  const {from, to} = flight
  // Interpolate the zoom geometrically and hold the center on a straight line in world space.
  const k = from.k * (to.k / from.k) ** e
  const mid = v => [v.x + size.w / 2 / v.k, v.y + size.h / 2 / v.k]
  const [ax, ay] = mid(from), [bx, by] = mid(to)
  const p = Math.abs(to.k - from.k) < 1e-6 ? e : (1 / from.k - 1 / k) / (1 / from.k - 1 / to.k)
  view = centered(ax + (bx - ax) * p, ay + (by - ay) * p, k)
  if (t === 1) { view = to; flight = null }
}

/* ---------- Drawing ---------- */

let queued = false
function redraw() {
  if (queued) return
  queued = true
  requestAnimationFrame(now => { queued = false; draw(now) })
}
function hexagon(x, y, r) {
  ctx.beginPath()
  for (let k = 0; k < 6; k++) ctx.lineTo(x + r * Math.cos(k * Math.PI / 3), y + r * Math.sin(k * Math.PI / 3))
  ctx.closePath()
}
// Stand-ins for when the server cannot read X4's own icons, in a shared 24-unit view box.
const BADGE = 'M-5 -10H5Q6 -10 6.6 -9L11.2 -1Q11.8 0 11.2 1L6.6 9Q6 10 5 10H-5Q-6 10 -6.6 9L-11.2 1Q-11.8 0 -11.2 -1L-6.6 -9Q-6 -10 -5 -10Z'
const GLYPHS = {
  fight: 'M0 -11L9 9L0 5L-9 9Z',
  heavy: 'M0 -11L9 4L0 0L-9 4ZM0 3L9 7V11L0 7L-9 11V7Z',
  trade: 'M0 -10L8 -3V8L0 5L-8 8V-3ZM-5 -1V3L0 1L5 3V-1L0 -5Z',
  mine: 'M0 -10L9 -1L0 9L-9 -1ZM0 -5L-4 -1L0 3L4 -1ZM-8 6L0 11L8 6V10L0 14L-8 10Z',
  other: 'M0 -10L7 -1V8L0 5L-7 8V-1Z',
  wharf: 'M0 -6L6 5L0 3L-6 5Z',
  shipyard: 'M0 -7L6 1L0 -1L-6 1ZM0 1L6 3V5L0 3L-6 5V3ZM0 5L5 7H-5Z',
  equipmentdock: 'M-6 -5H3L1 -2H-3V3H0L-2 6H-6ZM6 5H-2L0 2H3V-3H2L4 -6H6Z',
  tradestation: 'M-7 -1L-3 -6V-4H5V-1ZM7 1L3 6V4H-5V1Z',
  defence: 'M-6 -5H6V1L0 7L-6 1ZM-3 -2V0L0 3L3 0V-2Z',
  headquarters: 'M0 -7L7 0L0 7L-7 0ZM0 -4L-4 0L0 4L4 0ZM0 -2L2 0L0 2L-2 0Z',
  piratebase: 'M-6 -4L-4 -6L0 -2L4 -6L6 -4L2 0L6 4L4 6L0 2L-4 6L-6 4L-2 0Z',
  factory: 'M-6 5V-1L-2 -4V-1L2 -4V-1H3V-6H6V5ZM-4 1V3H-2V1ZM0 1V3H2V1Z',
  farm: 'M-6 6L-4 2Q-6 -4 6 -6Q6 5 -2 4L-4 7ZM-3 2L3 -3L-1 2Z',
  solar: 'M-6 -5H0L-1 -1H-7ZM1 -5H7L6 -1H0ZM-7 0H-1L-2 4H-8ZM0 0H6L5 4H-1Z',
  satellite: 'M-11 -6H-5V6H-11ZM-3 -4H3V4H-3ZM5 -6H11V6H5Z',
  probe: 'M-6 0L0 -8L6 0L0 8ZM-2 0L0 3L2 0L0 -3Z',
  beacon: 'M0 -9L4 -3L1 0V8H-1V0L-4 -3Z',
  gate: 'M-7 7A10 10 0 1 1 7 7L0 1ZM-7 3L0 -3L7 3A7.5 7.5 0 1 0 -7 3ZM-4 8L0 4L4 8L0 11Z',
  accelerator: 'M-10 0L0 -10L10 0L0 10ZM-6 0L0 6L6 0L0 -6ZM-3 1L0 -3L3 1L0 0Z',
  highway: 'M-9 -3L0 -10L9 -3V1L0 -6L-9 1ZM-9 5L0 -2L9 5V9L0 2L-9 9Z'
}
const LENGTH = {s: 6.5, m: 8, l: 10, xl: 12}
function glyph(item) {
  if (isShip(item)) return item.role === 'fight' && ['l','xl'].includes(item.size) ? 'heavy' : item.role
  if (item.kind === 'factory') {
    if (/farm|plantation|orchard/i.test(item.name)) return 'farm'
    if (/solar power|energy cell/i.test(item.name)) return 'solar'
  }
  return item.kind
}
const badged = item => !isShip(item) && !deployed(item) && !['gate', 'accelerator', 'highway'].includes(item.kind)
const shapes = new Map()
function path(d) {
  if (!shapes.has(d)) shapes.set(d, new Path2D(d))
  return shapes.get(d)
}
const FRAME = 2.35  // The game's textures leave a margin around the icon.
function symbol(x, y, r, item, fill, heading = 0) {
  const name = art?.of(item)
  ctx.save()
  ctx.translate(x, y)
  if (heading) ctx.rotate(heading)
  if (name) {
    // Steps of four pixels keep a slow zoom from tinting every icon again on each frame.
    const side = r * FRAME
    ctx.drawImage(art.tinted(name, fill, Math.ceil(side * devicePixelRatio / 4) * 4), -side / 2, -side / 2, side, side)
    ctx.restore()
    return
  }
  const icon = path(GLYPHS[glyph(item)] ?? GLYPHS.other)
  ctx.scale(r / 12, r / 12)
  ctx.strokeStyle = '#000'
  if (badged(item)) {
    const frame = path(BADGE)
    ctx.lineWidth = 3.6
    ctx.stroke(frame)
    ctx.fillStyle = '#00040a'
    ctx.fill(frame)
    ctx.strokeStyle = fill
    ctx.lineWidth = 1.65
    ctx.stroke(frame)
  } else {
    ctx.lineWidth = 2
    ctx.stroke(icon)
  }
  ctx.fillStyle = fill
  ctx.fill(icon, 'evenodd')
  ctx.restore()
}
function brackets(x, y, r, ink = '#fff') {
  const length = Math.max(5, r * .52)
  ctx.beginPath()
  for (const dx of [-1, 1]) for (const dy of [-1, 1]) {
    ctx.moveTo(x + dx * (r - length), y + dy * r)
    ctx.lineTo(x + dx * r, y + dy * r)
    ctx.lineTo(x + dx * r, y + dy * (r - length))
  }
  ctx.strokeStyle = '#000'
  ctx.lineWidth = 4
  ctx.stroke()
  ctx.strokeStyle = ink
  ctx.lineWidth = 1.8
  ctx.stroke()
}


// Build a single small translucent cloud texture once. Panning and following a
// ship only resample this tile. The hex mesh is decoration, not sensor coverage.
let clouds
function sectorTexture() {
  if (clouds) return clouds
  const tile = document.createElement('canvas')
  const n = tile.width = tile.height = 320
  const pen = tile.getContext('2d'), image = pen.createImageData(n, n), pixels = image.data
  let seed = 91
  const field = Float32Array.from({length: 65536}, () => ((seed = Math.imul(seed, 1664525) + 1013904223 >>> 0) / 4294967296))
  const noise = (x, y) => {
    const i = Math.floor(x), j = Math.floor(y), t = x - i, u = y - j
    const a = ((j & 255) << 8) + (i & 255), b = (a + 256) & 65535
    return (1-u) * ((1-t) * field[a] + t * field[(a+1)&65535]) +
      u * ((1-t) * field[b] + t * field[(b+1)&65535])
  }
  for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) {
    const i = 4 * (y * n + x)
    let v = 0
    for (let f = 1, a = .5; f <= 32; f *= 2, a *= .65)
      v += a * (noise((x + .55*y)*f/50, y*f/42) - .5)
    pixels[i] = 163
    pixels[i+1] = 194
    pixels[i+2] = 225
    pixels[i+3] = Math.max(0, v + .04) ** 1.6 * 115
  }
  pen.putImageData(image, 0, 0)
  clouds = tile
  return tile
}

function sectorSurface(s, x, y, r, id) {
  const hue = tint(id), radius = r - Math.min(1.5, r * .04)
  hexagon(x, y, radius)
  if (r < 36) ctx.fillStyle = mix(hue, id === 'ownerless' ? .2 : .42)
  else {
    const shade = ctx.createRadialGradient(x, y, 0, x, y, r)
    const k = id === 'ownerless' ? .47 : 1
    shade.addColorStop(0, mix(hue, .018))
    shade.addColorStop(.69, mix(hue, .06 * k))
    shade.addColorStop(.89, mix(hue, .145 * k))
    shade.addColorStop(1, mix(hue, .24 * k))
    ctx.fillStyle = shade
  }
  ctx.fill()
  if (r >= 36) {
    ctx.save()
    ctx.clip()
    ctx.translate(x, y)
    ctx.rotate((s.x + s.y) % 6)
    ctx.drawImage(sectorTexture(), -r*1.45, -r*1.45, 2.9*r, 2.9*r)
    ctx.restore()
  }
  if (r > 76) {
    // Faint, fixed-size mesh. Only path segments inside the viewport are built.
    ctx.save()
    ctx.clip()
    const u = 16, h = u * Math.sqrt(3)
    ctx.beginPath()
    const ox = x % (3*u), oy = y % h
    for (let i = Math.floor((Math.max(x-r,0)-ox)/(1.5*u))-1; ox+1.5*u*i < Math.min(x+r,size.w)+u; i++) {
      const cx = ox + 1.5*u*i, offset = oy + (i & 1) * h/2
      for (let cy = offset + h*Math.floor((Math.max(y-r,0)-offset)/h); cy < Math.min(y+r,size.h)+h; cy += h) {
        ctx.moveTo(cx-u,cy)
        ctx.lineTo(cx-u/2,cy-h/2)
        ctx.lineTo(cx+u/2,cy-h/2)
        ctx.lineTo(cx+u,cy)
      }
    }
    ctx.lineWidth = .85
    ctx.strokeStyle = 'rgba(143,174,201,.062)'
    ctx.stroke()
    ctx.restore()
    hexagon(x,y,radius)
    ctx.lineWidth = 6
    ctx.strokeStyle = mix(hue, .19)
    ctx.stroke()
  }
  ctx.lineWidth = r < 45 ? 1 : 1.8
  ctx.strokeStyle = mix(hue, r < 45 ? .88 : .76)
  ctx.stroke()
}


function text(value, x, y, px, fill, weight = 600) {
  ctx.font = weight + ' ' + px + 'px ' + FONT
  ctx.strokeStyle = 'rgba(7,11,18,.85)'
  ctx.lineWidth = 3.5
  ctx.lineJoin = 'round'
  ctx.strokeText(value, x, y)
  ctx.fillStyle = fill
  ctx.fillText(value, x, y)
}
const free = box => !taken.some(u => box[0] < u[2] && box[2] > u[0] && box[1] < u[3] && box[3] > u[1])
const onScreen = (x, y, r) => x > -r && y > -r && x < size.w + r && y < size.h + r

// From afar only a few names fit: where you are, what you picked, sectors under attack and those most in the news.
function important() {
  const busy = Object.entries(reports).sort((a, b) => b[1] - a[1]).slice(0, 5).map(([name]) => name)
  const attacked = plans.filter(p => p.phase === 'attacking').map(p => plain(p.sector))
  const ids = [picked?.sector, here()?.sector]
  return [...new Set([...ids.map(id => atlas.byId.get(id)), ...[...attacked, ...busy].map(name => atlas.byName.get(name))])]
    .filter(s => s && visible(s.id)).slice(0, 9)
}

function draw(now) {
  if (!active || !atlas || !size.w) return
  step(now)
  const panned = keys.move(view, now)
  const panning = panned !== view
  view = panned
  const target = following && picked?.object && object(picked.object)
  const position = target && spot(target, now)
  if (position && !flight) view = centered(...position, view.k)
  const ratio = devicePixelRatio || 1
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0)
  ctx.fillStyle = '#070b12'
  ctx.fillRect(0, 0, size.w, size.h)
  ctx.lineJoin = 'round'
  marks = []
  taken = []
  const k = view.k

  for (const c of atlas.clusters) {
    const [x, y] = toScreen([c.x, c.y])
    if (!onScreen(x, y, c.r * k) || !c.ids.some(visible)) continue
    hexagon(x, y, c.r * k - 1)
    ctx.strokeStyle = '#2b3a4e'
    ctx.lineWidth = 1
    ctx.stroke()
  }
  const lines = kindOf => {
    ctx.beginPath()
    for (const {kind, ends} of show.hidden ? atlas.links : seen?.links ?? []) {
      if (kind !== kindOf) continue
      const sides = ends.map(([id, x, y]) => ({s: atlas.byId.get(id), x, y}))
      const [a, b] = sides.map(({s, x, y}) => toScreen(place(s, x, y)))
      ctx.moveTo(...a)
      const dx = b[0] - a[0], dy = b[1] - a[1]
      const bend = Math.min(.13, 60 / (Math.hypot(dx, dy) || 1))
      ctx.bezierCurveTo(a[0]+dx*.35-dy*bend, a[1]+dy*.35+dx*bend,
        b[0]-dx*.35+dy*bend, b[1]-dy*.35-dx*bend, ...b)
    }
    ctx.stroke()
  }

  const shown = atlas.sectors.map(s => ({s, at: toScreen([s.x, s.y]), r: s.r * k})).filter(({at, r}) => onScreen(...at, r))
  for (const {s, at: [x, y], r} of shown) {
    if (visible(s.id)) sectorSurface(s, x, y, r, ownerOf(s))
  }
  ctx.strokeStyle = '#40536b'
  ctx.lineWidth = Math.min(3, .8 + k / 40)
  lines('gate')
  if (show.highways) {
    ctx.strokeStyle = ROAD
    ctx.setLineDash([3, 2])
    lines('highway')
    ctx.setLineDash([])
  }

  for (const {s, r} of shown) {
    if (!visible(s.id)) continue
    if (show.highways) {
      ctx.strokeStyle = ROAD
      ctx.lineWidth = Math.min(2, Math.max(.8, r / 120))
      for (const road of s.roads) {
        ctx.beginPath()
        for (const p of road) ctx.lineTo(...toScreen(place(s, ...p)))
        ctx.stroke()
      }
    }
    if (r < 45) continue
    for (const {kind, ends} of show.highways ? (show.hidden ? atlas.links : seen?.links ?? []) : []) {
      if (kind !== 'highway' || !ends.some(e => e[0] === s.id)) continue
      const [own, other] = ends[0][0] === s.id ? ends : [ends[1], ends[0]]
      const [hx, hy] = toScreen(place(s, own[1], own[2])), hr = Math.min(11, 4 + r / 60)
      const [tx, ty] = toScreen(place(atlas.byId.get(other[0]), other[1], other[2]))
      const heading = Math.atan2(tx - hx, hy - ty) + (own === ends[0] ? 0 : Math.PI)
      symbol(hx, hy, hr, {kind: 'highway'}, ROAD, heading)
      marks.push({type: 'gate', item: {kind: 'highway', to: other[0], away: own === ends[0]}, sector: s, x: hx, y: hy, r: hr})
    }
    for (const gate of s.gates) {
      if (!show.hidden && !seen?.gate(s.id, gate.x, gate.y)) continue
      const g = show.hidden || !gate.to || seen.connected(s.id, gate.x, gate.y)
        ? gate : {...gate, to: null, unknown: true}
      const [gx, gy] = toScreen(place(s, g.x, g.y)), gr = Math.min(13, 4 + r / 55)
      symbol(gx, gy, gr, {kind: g.kind === 'accelerator' ? 'accelerator' : 'gate'}, g.to ? GATE : '#53657b')
      marks.push({type: 'gate', item: g, sector: s, x: gx, y: gy, r: gr})
      if (r > 330 && g.to) {
        ctx.textAlign = 'center'
        const name = nameOf(atlas.byId.get(g.to))
        ctx.font = '500 13px ' + FONT
        const half = ctx.measureText(name).width / 2
        // Gates often stand in pairs. The second name goes above.
        const box = [gr + 15, -gr - 6].map(dy => [gx - half, gy + dy - 12, gx + half, gy + dy + 4]).find(free)
        if (box) {
          taken.push(box)
          text(name, gx, box[3] - 4, 13, '#9aa8ba', 500)
        }
      }
    }
  }

  if (live) {
    const focus = picked?.sector ?? object(picked?.object)?.sector
    const moving = drawObjects(now, detailSector(shown.filter(({s}) => visible(s.id)), focus, size.w, size.h))
    if (moving && !calm.matches && !flight && !panning && !document.hidden && !motionTimer) {
      motionTimer = setTimeout(() => { motionTimer = null; redraw() }, 50)
    }
  }
  drawNews(shown)

  // From afar, name the territories. Sector names replace them once most of them fit.
  if (k < 3.6) {
    ctx.textAlign = 'center'
    const used = []
    for (const t of territories(atlas, s => visible(s.id) ? ownerOf(s) : null)) {
      const [x, y] = toScreen([t.at.x, t.at.y]), px = Math.min(19, 12 + t.size)
      ctx.font = '600 ' + px + 'px ' + FONT
      const name = REALMS[t.owner] ?? shortName(t.owner), half = ctx.measureText(name).width / 2 + 4
      if (used.some(u => Math.abs(u.x - x) < u.half + half && Math.abs(u.y - y) < 20)) continue
      used.push({x, y, half})
      taken.push([x - half, y - px * .6, x + half, y + px * .6])
      text(name, x, y + px * .35, px, '#c3cddb')
    }
    for (const s of important()) {
      const [x, y] = toScreen([s.x, s.y]), r = s.r * k, px = 12
      if (!onScreen(x, y, r)) continue
      ctx.font = '600 ' + px + 'px ' + FONT
      const half = ctx.measureText(s.name).width / 2 + 3
      const spot = [y + r * .87 + px, y - r * .87 - 4].map(base => [base, [x - half, base - px, x + half, base + 3]]).find(([, box]) => free(box))
      if (!spot) continue
      taken.push(spot[1])
      text(s.name, x, spot[0], px, '#fff')
    }
  }
  for (const {s, at: [x, y], r} of shown) {
    const px = r < 60 ? 11.5 : Math.min(20, 11 + r / 40)
    ctx.font = '600 ' + px + 'px ' + FONT
    if (k < 3.6 || r < 70 || !visible(s.id)) continue
    const label = s.name, wide = ctx.measureText(label).width
    const top = r >= 45
    if (wide > r * (top ? 1.45 : 1.9)) {
      // Break long names once, near the middle, before giving up on them.
      const words = label.split(' ')
      const cut = words.length > 1 ? words.map((_, i) => [words.slice(0, i).join(' '), words.slice(i).join(' ')]).slice(1)
        .sort((a, b) => Math.max(a[0].length, a[1].length) - Math.max(b[0].length, b[1].length))[0] : null
      if (!cut || Math.max(...cut.map(w => ctx.measureText(w).width)) > r * (top ? 1.45 : 1.8)) continue
      ctx.textAlign = 'center'
      const base = top ? y - r * .866 + px + 6 : y + px * .35 - px * .55
      cut.forEach((w, i) => text(w, x, base + i * px * 1.1, px, '#c3cddb'))
      continue
    }
    ctx.textAlign = 'center'
    text(label, x, top ? y - r * .866 + px + 6 : y + px * .35, px, '#c3cddb')
  }

  drawSelection()
  const [cx, cy] = toWorld(size.w / 2, size.h / 2), middle = sectorAt(atlas, cx, cy)
  const bar = middle && visible(middle.id) && middle.r * k > 200 ? scaleBar(perKm(middle) * k, 130) : null
  $('scale').hidden = !bar
  if (bar) {
    $('scale').firstChild.style.width = bar.pixels + 'px'
    $('scale').lastChild.textContent = bar.km < 1 ? bar.km * 1000 + ' m' : bar.km + ' km'
  }
  if (flight || panning) redraw()
}

/** World position of an object, in between two readings for a moving ship. */
function spot(item, now = performance.now()) {
  const sector = atlas.byId.get(item.sector)
  if (!sector) return null
  const path = isShip(item) && paths.get(item.id)
  return place(sector, ...(path ? along(path, now) : [item.x, item.y]))
}
function drawObjects(now, detail) {
  let moving = false
  const labels = []
  const put = item => {
    const sector = atlas.byId.get(item.sector)
    if (!sector || !visible(sector.id)) return
    const ship = isShip(item), beacon = deployed(item)
    // The game's ship icons already differ in size within the same frame.
    const r = ship ? (art ? 8 : LENGTH[item.size] ?? 7) : beacon ? 9 : item.kind === 'factory' ? 13 : item.kind === 'defence' ? 17 : 20
    const [x, y] = toScreen(spot(item, now))
    if (!onScreen(x, y, 24)) return
    const zoomed = Math.min(1.25, .72 + sector.r * view.k / 1050, Math.max(.41, sector.r * view.k / 95))
    const mark = {type: 'object', item, x, y, r: Math.max(selected === item || aboard === item ? 10 : 0, r * zoomed)}
    const path = ship && paths.get(item.id)
    if (path?.span && now < path.start + path.span) moving = true
    symbol(x, y, mark.r, item, contactColor(item, show.factions, aboard === item), item.heading ?? path?.heading)
    marks.push(mark)
    taken.push([x - mark.r, y - mark.r, x + mark.r, y + mark.r])
    if (sector.r * view.k > (item.owner === YOURS ? 260 : isShip(item) ? 1150 : 350)) labels.push(mark)
  }
  const mine = s => s.owner === YOURS
  const selected = object(picked?.object), aboard = object(live.player?.id)
  if (show.stations) for (const s of index.landmarks) if (s !== selected) put(s)
  for (const item of index.bySector.get(detail) ?? []) {
    if (item === selected || item === aboard) continue
    if (isShip(item) ? !item.docked && (mine(item) || show.others) : show.stations) put(item)
  }
  if (aboard && isShip(aboard) && aboard !== selected) put(aboard)
  if (selected) put(selected)
  // Skip a name that would land on an earlier one.
  ctx.textAlign = 'left'
  for (const m of labels.sort((a, b) => mine(b.item) - mine(a.item) || isShip(a.item) - isShip(b.item))) {
    const x = m.x, y = m.y + m.r + (m.item === selected ? 23 : 16)
    ctx.textAlign = 'center'
    ctx.font = '600 13px ' + FONT
    const half = ctx.measureText(m.item.name).width / 2
    const box = [x - half, y - 12, x + half, y + 4]
    if (!free(box)) continue
    taken.push(box)
    text(m.item.name, x, y, 13, m.item === aboard ? '#ccffcc' : mine(m.item) ? '#4dff4d' : '#c3cddb')
  }
  return moving
}

function drawNews(shown) {
  for (const {s, at: [x, y], r} of shown) {
    if (!visible(s.id)) continue
    if (show.plans && !secret) {
      plans.filter(p => plain(p.sector) === s.name).slice(0, 3).forEach((p, i) => {
        hexagon(x, y, r + 2.5 + i * 4)
        ctx.strokeStyle = tint(p.faction)
        ctx.lineWidth = p.phase === 'attacking' ? 2.6 : 1.8
        ctx.setLineDash(p.phase === 'preparing' ? [7, 5] : p.phase === 'retreating' ? [2, 4] : [])
        ctx.stroke()
        ctx.setLineDash([])
      })
    }
    const n = reports[s.name]
    if (show.reports && n) {
      if (r < 45) { ctx.beginPath(); ctx.arc(x, y - (r > 23 ? r * .55 : 0), 2.2, 0, 7); ctx.fillStyle = '#fff'; ctx.fill() }
      else {
        ctx.textAlign = 'center'
        text(n + (n === 1 ? ' report' : ' reports'), x, y + r * .866 - 8, 13, '#c3cddb', 500)
      }
    }
    // Too small to show each ship, so mark where the player has something.
    if (index?.yours.has(s.id) && r < 140) { ctx.beginPath(); ctx.arc(x, y + r * .55, 2.4, 0, 7); ctx.fillStyle = '#7be495'; ctx.fill() }
  }
}

function drawSelection() {
  const sector = picked?.sector && atlas.byId.get(picked.sector)
  if (sector) {
    hexagon(...toScreen([sector.x, sector.y]), sector.r * view.k + 1)
    ctx.strokeStyle = '#fff'
    ctx.lineWidth = 2
    ctx.stroke()
  }
  const item = picked?.object && object(picked.object)
  const mark = item && marks.find(m => m.item === item)
  if (mark) brackets(mark.x, mark.y, mark.r + 5)
  const you = here()
  if (!you) return
  const s = atlas.byId.get(you.sector)
  if (!live) {
    hexagon(...toScreen([s.x, s.y]), s.r * view.k + .5)
    ctx.strokeStyle = '#4dff4d'
    ctx.lineWidth = 2
    ctx.stroke()
  } else if (!marks.some(m => m.type === 'object' && m.item.id === you.id)) {
    // The player may be on foot or aboard a ship outside the survey.
    const [x, y] = toScreen(place(s, you.x, you.y))
    ctx.beginPath()
    ctx.arc(x, y, 4, 0, 7)
    ctx.strokeStyle = '#000'
    ctx.lineWidth = 2
    ctx.stroke()
    ctx.fillStyle = '#ccffcc'
    ctx.fill()
  }
}
/** Where the player is. The news feed only knows the sector, so that is the fallback. */
function here() {
  if (live?.player && atlas.byId.has(live.player.sector)) return live.player
  const s = !live && news && atlas.byName.get(plain(news.sector))
  return s ? {sector: s.id, x: s.center[0], y: s.center[1], name: news.ship, id: ''} : null
}

/* ---------- Details ---------- */

function icon(item, id) {
  const name = item && art?.of(item)
  if (name) {
    const node = el('canvas', 'icon'), pixels = Math.ceil(40 * devicePixelRatio)
    node.width = node.height = pixels
    node.getContext('2d').drawImage(art.tinted(name, contactColor(item, show.factions, item.id === live?.player?.id), pixels), 0, 0)
    node.setAttribute('aria-hidden', 'true')
    return node
  }
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg')
  svg.setAttribute('viewBox', '-14 -14 28 28')
  svg.setAttribute('aria-hidden', 'true')
  const ink = item ? contactColor(item, show.factions, item.id === live?.player?.id) : tint(id)
  const add = (d, fill, outline) => {
    const shape = document.createElementNS(svg.namespaceURI, 'path')
    shape.setAttribute('d', d)
    shape.setAttribute('fill', fill)
    shape.setAttribute('fill-rule', 'evenodd')
    if (outline) {
      shape.setAttribute('stroke', outline)
      shape.setAttribute('stroke-width', '2')
    }
    svg.append(shape)
  }
  if (item && badged(item)) add(BADGE, '#00040a', ink)
  add(item ? GLYPHS[glyph(item)] ?? GLYPHS.other : BADGE, ink)
  return svg
}
function row(item, side, note, more = '') {
  if (item.id && item.id === live?.player?.id) note = ['You are aboard', note].filter(Boolean).join(' · ')
  const node = el('button', 'item', icon(item, item.owner), el('b', '', item.name || item.id), el('small', '', side), note ? el('small', 'under', note) : null)
  node.title = (item.name || '') + ' ' + item.id + more
  node.onclick = () => pick({object: item.id}, true)
  node.setAttribute('aria-current', picked?.object === item.id)
  return node
}
const place_ = item => atlas.byId.has(item.sector) ? nameOf(atlas.byId.get(item.sector)) : 'In transit'
const count = (n, unit) => n + ' ' + unit + (n === 1 ? '' : 's')
function some(items, limit, make) {
  const rest = items.length - limit
  return [...items.slice(0, limit).map(make), ...(rest > 0 ? [el('p', 'quiet', 'and ' + rest + ' more. Search to find one.')] : [])]
}

function sectorDetail(s) {
  if (!visible(s.id)) return [el('h2', '', 'Undiscovered sector'), el('p', 'quiet', 'Your own map does not show this sector yet.')]
  const id = ownerOf(s), you = here(), away = you && distance(atlas, you.sector, s.id, seen.routes)
  const acts = el('div', 'acts')
  const link = el('a', 'link', 'Read its reports')
  link.href = '/#sector=' + encodeURIComponent(s.name)
  const zoom = el('button', 'link', 'Zoom here')
  zoom.onclick = () => fly(sectorView(s))
  acts.append(link, zoom)
  const parts = [el('h2', '', s.name),
    el('p', 'owner', icon(null, id), id === 'ownerless' ? 'Unclaimed' : id ? profileLink(id) : 'No owner reading yet'),
    el('p', 'quiet', away == null ? (you ? 'No known route' : '') : away === 0 ? 'You are here.' : count(away, 'sector') + ' away from you'), acts]
  const threats = show.plans && !secret ? plans.filter(p => plain(p.sector) === s.name) : []
  if (threats.length) parts.push(el('h3', '', 'Invasion plans'), ...threats.map(p =>
    el('div', 'item', icon(null, p.faction), el('b', '', fullName(p.faction)), el('small', '', {attacking: 'Attacking', preparing: 'Preparing', retreating: 'Withdrawing'}[p.phase] ?? ''))))
  if (live) {
    const ships = live.ships.filter(i => i.sector === s.id), stations = live.stations.filter(i => i.sector === s.id)
    const mine = ships.filter(i => i.owner === YOURS)
    if (ships.length) parts.push(el('h3', '', 'Ships in view'), ...strength(ships).map(side => el('div', 'item', icon(null, side.owner),
      el('b', '', side.owner === YOURS ? 'Yours' : fullName(side.owner)), el('small', '', count(side.ships, 'ship') + (side.armed ? ', ' + side.armed + ' combat' : '')))))
    else parts.push(el('h3', '', 'Ships in view'), el('p', 'quiet', live.missing.some(k => k === 'own' || k === 'contacts') || live.truncated.length
      ? 'Ship survey incomplete.' : 'No ships in view.'))
    if (mine.length) parts.push(el('h3', '', 'Your ships here'), ...some(fleets(mine), 12, f => row(f.lead, SIZES[f.lead.size] ?? '', f.wing.length ? 'Leads ' + count(f.wing.length, 'ship') : '')))
    const order = i => (i.owner === YOURS ? 0 : 1) + (i.kind === 'factory' ? 4 : deployed(i) ? 8 : 0)
    if (stations.length) parts.push(el('h3', '', count(stations.filter(i => !deployed(i)).length, 'known station')),
      ...some(stations.sort((a, b) => order(a) - order(b) || a.name.localeCompare(b.name)), 25, i => row(i, i.kind === 'factory' ? '' : describe(i))))
  }
  const stories = show.reports ? (news?.news ?? []).filter(n => sectorsOf(n).includes(s.name)) : []
  if (stories.length) parts.push(el('h3', '', 'Reports in ' + span(range)), ...stories.slice(0, 6).map(n => {
    const node = el('a', 'item story', el('b', '', n.title), el('small', '', clock(n.time)), el('small', 'under', kind(n)))
    node.style.setProperty('--story', storyColor(n))
    node.href = link.href + (n.id == null ? '' : '&story=' + n.id)
    node.title = 'Read this report in GalNet News'
    return node
  }))
  return parts
}

function objectDetail(item) {
  const s = atlas.byId.get(item.sector), you = here()
  const facts = [describe(item) + ' ' + item.id]
  if (item.id && you?.id === item.id) facts.push('You are aboard')
  if (item.docked) facts.push('Docked')
  const acts = el('div', 'acts')
  const follow = el('button', 'link', following ? 'Stop following' : 'Follow')
  follow.setAttribute('aria-pressed', following)
  follow.onclick = () => {
    keys.clear()
    following = !following
    if (following && s && s.r * view.k < 150) fly({...sectorView(s)})
    details(); redraw()
  }
  const open = el('button', 'link', 'Show its sector')
  open.onclick = () => pick({sector: item.sector}, true)
  if (isShip(item)) acts.append(follow)
  if (s) acts.append(open)
  const parts = [el('h2', '', item.name || item.id),
    el('p', 'owner', icon(null, item.owner), item.owner === YOURS ? 'Yours' : fullName(item.owner)), el('p', '', facts.join(' · ')),
    el('p', 'quiet', place_(item) + (you && you.sector === item.sector && you.id !== item.id && live?.player
      ? ', ' + Math.round(Math.hypot(you.x - item.x, you.y - item.y)) + ' km from you' : '')), acts]
  if (isShip(item)) {
    const leader = item.leader && object(item.leader)
    if (leader) parts.push(el('h3', '', 'Follows'), row(leader, SIZES[leader.size] ?? '', place_(leader)))
    const wing = live.ships.filter(i => i.leader === item.id)
    if (wing.length) parts.push(el('h3', '', count(wing.length, 'ship') + ' in its command'), ...some(wing, 25, i => row(i, SIZES[i.size] ?? '', i.sector === item.sector ? '' : place_(i))))
  }
  return parts
}

function propertyDetail() {
  if (!live) {
    const parts = [el('h2', '', 'Galaxy'), el('p', '', 'Select a sector to see its owner, gates and reports.')]
    const busy = Object.entries(reports).filter(([name]) => atlas.byName.has(name) && visible(atlas.byName.get(name).id)).sort((a, b) => b[1] - a[1]).slice(0, 8)
    if (busy.length) parts.push(el('h3', '', 'Most reported in ' + span(range)), ...busy.map(([name, n]) => sectorRow(atlas.byName.get(name), count(n, 'report'))))
    return parts
  }
  const groups = fleets(live.ships), stations = live.stations.filter(s => s.owner === YOURS && !deployed(s))
  const parts = [el('h2', '', 'Your property')]
  if (!groups.length && !stations.length) return [...parts, el('p', 'quiet', 'No ships or stations reported yet.')]
  if (stations.length) parts.push(el('h3', '', count(stations.length, 'station')), ...some(stations, 40, s => row(s, '', place_(s))))
  parts.push(el('h3', '', count(groups.reduce((n, g) => n + 1 + g.wing.length, 0), 'ship')),
    ...some(groups, 80, g => row(g.lead, SIZES[g.lead.size] ?? '', [place_(g.lead), g.wing.length ? 'leads ' + count(g.wing.length, 'ship') : '', g.lead.docked ? 'docked' : ''].filter(Boolean).join(', '))))
  return parts
}
function sectorRow(s, side) {
  const node = el('button', 'item', icon(null, ownerOf(s)), el('b', '', s.name), el('small', '', side))
  node.onclick = () => pick({sector: s.id}, true)
  return node
}

let shownDetail = ''
function details() {
  if (!atlas) return
  const target = $('target'), selected = object(picked?.object)
  target.hidden = !selected
  if (selected) {
    const label = el('b', '', selected.name || selected.id)
    label.style.color = contactColor(selected, show.factions, selected.id === live?.player?.id)
    target.replaceChildren(icon(selected, selected.owner), label, el('span', '', selected.id),
      el('small', '', [following ? 'Following' : '', describe(selected), place_(selected)].filter(Boolean).join(' · ')))
  }
  const query = $('search').value
  let parts, key
  if (query.trim()) {
    const found = search(query, atlas, live, visible)
    key = 'search ' + query
    parts = found.length ? found.map(({type, item}) => type === 'sector' ? sectorRow(item, 'Sector') : row(item, isShip(item) ? SIZES[item.size] ?? '' : '', place_(item) + ' · ' + item.id))
      : [el('p', 'quiet', 'Nothing on your map matches. Ships only appear while your property can see them.')]
  } else if (picked?.object) {
    const item = object(picked.object)
    key = picked.object
    if (item) parts = objectDetail(item)
    else parts = [el('h2', '', 'Contact lost'), el('p', 'quiet', picked.object + ' is out of sight or gone.')]
  } else if (picked?.sector) {
    key = picked.sector
    parts = sectorDetail(atlas.byId.get(picked.sector))
  } else { key = 'property'; parts = propertyDetail() }
  const box = $('detail'), focus = box.contains(root.activeElement) ? [...box.querySelectorAll('button,a')].indexOf(root.activeElement) : -1
  const top = key === shownDetail ? box.scrollTop : 0
  box.replaceChildren(...parts)
  shownDetail = key
  box.scrollTop = top
  if (focus >= 0) box.querySelectorAll('button,a')[focus]?.focus({preventScroll: true})
}

function mapPath() {
  const sector = picked?.sector && atlas?.byId.get(picked.sector)
  return sector && visible(sector.id) ? '/map#sector=' + encodeURIComponent(sector.name) : '/map'
}
function pick(next, move = false) {
  picked = next
  following = false
  $('search').value = ''
  const sector = next && atlas.byId.get(next.sector ?? object(next.object)?.sector)
  // Keep the address on the sector, so that a reload or a link from GalNet News lands in the same place.
  history.replaceState(null, '', mapPath())
  if (move && sector) {
    if (next.sector) fly(sectorView(sector))
    else {
      const [x, y] = spot(object(next.object))
      fly(centered(x, y, Math.max(view.k, sectorView(sector).k)))
    }
  }
  details()
  redraw()
}

/* ---------- Pointer and keys ---------- */

function under(px, py) {
  let best = null
  for (const m of marks) {
    const d = Math.hypot(m.x - px, m.y - py)
    // Prefer the closest, and objects over the gate they sit on.
    if (d <= Math.max(9, m.r + 3) && (!best || d <= best.d)) best = {...m, d}
  }
  if (best) return best
  const s = sectorAt(atlas, ...toWorld(px, py))
  return s ? {type: 'sector', item: s} : null
}
const YOU = 'You are here'
function sectorFacts(s) {
  const id = ownerOf(s), inside = live ? [...live.ships, ...live.stations].filter(i => i.sector === s.id && !deployed(i)) : []
  const yours = inside.filter(i => i.owner === YOURS), ships = yours.filter(isShip).length
  const armed = inside.filter(i => isShip(i) && i.role === 'fight' && i.stance === 'hostile').length
  return [id === 'ownerless' ? 'Unclaimed' : id ? fullName(id) : 'No owner reading yet',
    ...plans.filter(p => plain(p.sector) === s.name).slice(0, 3).map(p => fullName(p.faction) + {attacking: ' is attacking', preparing: ' prepares to attack', retreating: ' is withdrawing'}[p.phase]),
    reports[s.name] ? count(reports[s.name], 'report') + ' in ' + span(range) : '',
    yours.length ? 'Yours: ' + [ships && count(ships, 'ship'), yours.length > ships && count(yours.length - ships, 'station')].filter(Boolean).join(', ') : '',
    armed ? count(armed, 'hostile warship') + ' in view' : '', here()?.sector === s.id ? YOU : '']
}
function tag(px, py) {
  const node = $('tag')
  node.hidden = !hover
  if (!hover) return
  const {type, item} = hover
  const lines = type === 'sector' ? [nameOf(item), ...(visible(item.id) ? sectorFacts(item) : [])]
    : type === 'gate' ? [{accelerator: 'Accelerator', highway: 'Superhighway'}[item.kind] ?? 'Jump gate',
      item.to ? (item.away === false ? 'From ' : 'To ') + nameOf(atlas.byId.get(item.to)) : item.unknown ? 'Destination undiscovered' : 'No fixed destination']
    : [item.name || item.id, (item.owner === YOURS ? 'Yours' : shortName(item.owner)) + ', ' + describe(item)[0].toLowerCase() + describe(item).slice(1)]
  node.replaceChildren(lines[0], ...lines.slice(1).filter(Boolean).map(text => el('small', text === YOU ? 'you' : '', text)))
  const x = Math.min(px + 16, size.w - node.offsetWidth - 8), y = py + 18 + node.offsetHeight > size.h ? py - node.offsetHeight - 10 : py + 18
  node.style.transform = `translate(${Math.max(8, x)}px,${y}px)`
}

const fingers = new Map()
let press = null
const at = e => { const b = canvas.getBoundingClientRect(); return [e.clientX - b.left, e.clientY - b.top] }
canvas.onpointerdown = e => {
  if (e.button) return
  keys.clear()
  canvas.setPointerCapture(e.pointerId)
  fingers.set(e.pointerId, at(e))
  if (fingers.size === 1) press = {from: at(e), moved: false}
}
canvas.onpointermove = e => {
  if (!atlas) return
  const [x, y] = at(e), old = fingers.get(e.pointerId)
  if (old) {
    const spread = () => { const [a, b] = [...fingers.values()]; return Math.hypot(a[0] - b[0], a[1] - b[1]) }
    const before = fingers.size === 2 ? spread() : 0
    fingers.set(e.pointerId, [x, y])
    if (Math.hypot(x - press.from[0], y - press.from[1]) > 4) press.moved = true
    if (press.moved) {
      flight = null
      if (following) { following = false; details() }
      const share = fingers.size === 2 ? 2 : 1
      view = {...view, x: view.x - (x - old[0]) / view.k / share, y: view.y - (y - old[1]) / view.k / share}
      if (before > 10) {
        const [a, b] = [...fingers.values()], {min, max} = limits()
        view = zoomAt(view, spread() / before, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2, min, max)
      }
      canvas.className = 'drag'
      hover = null
      tag()
      redraw()
    }
    return
  }
  hover = under(x, y)
  canvas.className = hover ? 'on' : ''
  tag(x, y)
}
canvas.onpointerup = canvas.onpointercancel = e => {
  const mine = fingers.delete(e.pointerId)
  canvas.className = ''
  if (!mine || fingers.size || press?.moved || e.type === 'pointercancel') return
  const found = under(...at(e))
  if (!found) pick(null)
  else if (found.type === 'gate') {
    const through = found.item.away !== false && found.item.to && visible(found.item.to)
    pick({sector: through ? found.item.to : found.sector.id}, !!through)
  }
  else pick(found.type === 'sector' ? {sector: found.item.id} : {object: found.item.id})
}
canvas.onpointerleave = () => { hover = null; tag() }
canvas.ondblclick = e => {
  const s = sectorAt(atlas, ...toWorld(...at(e)))
  if (s) fly(sectorView(s))
}
function zoomBy(factor, px = size.w / 2, py = size.h / 2) {
  flight = null
  const {min, max} = limits()
  view = zoomAt(view, factor, px, py, min, max)
  redraw()
}
canvas.addEventListener('wheel', e => {
  e.preventDefault()
  if (!atlas) return
  zoomBy(Math.exp(-Math.max(-120, Math.min(120, e.deltaMode ? e.deltaY * 33 : e.deltaY)) * .0022), ...at(e))
  hover = null
  tag()
}, {passive: false})
function manualPan() {
  flight = null
  if (following) { following = false; details() }
  hover = null
  canvas.className = ''
  tag()
}
// The map can open with focus on the back link or the page itself. In the
// shadow tree the event target seen by window is the host, even for search.
const editing = node => node?.isContentEditable || node?.matches?.('input, textarea, select, [role="textbox"]')
window.addEventListener('keydown', e => {
  if (!active || !atlas || document.hidden || fingers.size || editing(e.composedPath()[0]) || !keys.press(e)) return
  e.preventDefault()
  manualPan()
  view = keys.move(view, performance.now())
  redraw()
})
window.addEventListener('keyup', e => {
  if (active && keys.release(e, performance.now())) redraw()
})
window.addEventListener('blur', keys.clear)
root.addEventListener('focusin', e => { if (editing(e.target)) keys.clear() })
canvas.onkeydown = e => {
  const move = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[e.key]
  if (move) { manualPan(); view = {...view, x: view.x + move[0] * 80 / view.k, y: view.y + move[1] * 80 / view.k}; redraw() }
  else if (e.key === '+' || e.key === '=') zoomBy(1.4)
  else if (e.key === '-') zoomBy(1 / 1.4)
  else if (e.key === 'Escape') pick(null)
  else return
  e.preventDefault()
}
$('toggle').onclick = () => {
  const hidden = $('panel').hidden = !$('panel').hidden
  root.host.classList.toggle('expanded', hidden)
  $('toggle').setAttribute('aria-expanded', String(!hidden))
  $('toggle').title = (hidden ? 'Show' : 'Hide') + ' information'
  $('toggle').setAttribute('aria-label', $('toggle').title)
}
$('in').onclick = () => zoomBy(1.6)
$('out').onclick = () => zoomBy(1 / 1.6)
$('whole').onclick = () => { following = false; details(); fly(wholeView()) }
$('me').onclick = () => {
  const you = here()
  if (!you) return
  const s = atlas.byId.get(you.sector)
  if (following) { following = false; details() }
  if (live?.player) fly(centered(...place(s, you.x, you.y), sectorView(s).k * 1.3))
  else fly(sectorView(s))
}
$('search').oninput = details
$('search').onkeydown = e => {
  if (e.key === 'Escape') { e.target.value = ''; details() }
  if (e.key === 'Enter') $('detail').querySelector('button.item')?.click()
}
for (const [key, [label]] of Object.entries(LAYERS)) {
  const node = el('button', '', label)
  node.setAttribute('aria-pressed', show[key])
  node.onclick = () => {
    show[key] = !show[key]
    node.setAttribute('aria-pressed', show[key])
    try { localStorage.setItem('galnet.map', JSON.stringify(show)) } catch {}
    if (key === 'hidden') {
      hover = null
      tag()
      status()
    }
    legend()
    details()
    redraw()
  }
  $('shown').append(node)
}

function legend() {
  $('key').hidden = !keyed
  $('showLegend').setAttribute('aria-expanded', String(keyed))
  if (!keyed) return
  const shape = (tagName, attributes) => {
    const node = document.createElementNS('http://www.w3.org/2000/svg', tagName)
    for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value)
    return node
  }
  const points = r => [0, 1, 2, 3, 4, 5].map(i => (12 + r * Math.cos(i * Math.PI / 3)).toFixed(1) + ',' + (12 + r * Math.sin(i * Math.PI / 3)).toFixed(1)).join(' ')
  const six = (attributes, r = 9) => shape('polygon', {points: points(r), fill: 'none', ...attributes})
  const dot = fill => shape('circle', {cx: 12, cy: 12, r: 3.2, fill})
  const line = (stroke, dash = 'none') => shape('path', {d: 'M1 12H23', stroke, 'stroke-width': 2.2, 'stroke-dasharray': dash})
  const ship = fill => shape('path', {d: GLYPHS.other, transform: 'translate(12 12) scale(.85)', fill, stroke: '#000'})
  const contact = stance => contactColor({owner: 'argon', stance}, false)
  const ring = dash => six({stroke: tint('split'), 'stroke-width': 2.2, 'stroke-dasharray': dash}, 10)
  const rows = [
    [[six({fill: mix(tint('argon'), .42), stroke: tint('argon'), 'stroke-width': 1.6})], 'Sector, in the color of its owner'],
    [[six({fill: mix(tint('ownerless'), .2), stroke: tint('ownerless'), 'stroke-width': 1.6})], 'Unclaimed sector'],
    [[line(GATE)], 'Jump gate connection'],
    show.highways && [[line(ROAD, '4 2.5')], 'Superhighway'],
    live && [[ship(contact('own'))], 'Yours'],
    ...(!live ? [] : show.factions ? [[[ship(tint('teladi'))], 'Others, in the color of their faction']]
      : [[[ship(contact('neutral'))], 'Neutral or friendly'], [[ship(contact('enemy'))], 'Enemy'], [[ship(contact('hostile'))], 'Hostile']]),
    live && [[dot('#7be495')], 'You own something in this sector'],
    show.reports && [[dot('#fff')], 'Reports from this sector'],
    ...(show.plans && !secret ? [[[ring('none')], 'Invasion under way'], [[ring('5 3')], 'Invasion in preparation'], [[ring('1.5 3')], 'Attackers withdrawing']] : [])
  ].filter(Boolean)
  $('key').replaceChildren(...rows.map(([shapes, text]) => {
    const svg = shape('svg', {viewBox: '0 0 24 24', 'aria-hidden': 'true'})
    svg.append(...shapes)
    return el('p', '', svg, el('span', '', text))
  }))
}
$('showLegend').onclick = () => {
  keyed = !keyed
  try { localStorage.setItem('galnet.legend', keyed ? '1' : '0') } catch {}
  legend()
}

/* ---------- Data ---------- */

function status() {
  const waiting = live?.missing.filter(k => live.surveyed[k] == null) ?? []
  const expired = live?.missing.filter(k => live.surveyed[k] != null) ?? []
  const label = !live ? news ? news.stale ? 'Stale' : 'News only' : 'Offline' : expired.length ? 'Stale' : waiting.length ? 'Surveying' : 'Live'
  $('source').textContent = label
  $('source').className = label === 'Live' ? 'live' : ''
  const perf = live?.performance
  // The bridge measures its callbacks only while its debug logging is on.
  $('source').title = perf?.count ? [
    'Map callbacks, last 60 seconds',
    'Average ' + perf.meanMs + ' ms, peak ' + perf.maxMs + ' ms',
    ...Object.entries(perf.sections).map(([name, s]) => name + ' · ' + s.rows + ' rows in ' + s.seconds.toFixed(2) + ' game seconds, largest batch ' + s.maxBatch)
  ].join('\n') : ''
  const time = live?.time ?? news?.time
  $('time').textContent = time == null ? '' : clock(time)
  $('me').disabled = !here()
  const notices = []
  if (!live) notices.push(news?.stale ? 'X4 is not sending data. Showing sectors and reports from ' + clock(news.time) + '.'
    : show.hidden ? 'Layout only. Live positions unavailable.'
    : 'Waiting for the game. Enable Undiscovered to reveal the full layout.')
  if (expired.length) notices.push('Outdated readings hidden · ' + expired.join(', '))
  if (waiting.length) notices.push('Waiting for ' + waiting.join(', '))
  if (live?.truncated.length) notices.push('Incomplete survey · ' + live.truncated.join(', '))
  $('notice').hidden = !notices.length
  $('notice').textContent = notices.join(' · ')
}
async function get(path) {
  const response = await fetch(path, {signal: AbortSignal.timeout(3000)})
  if (!response.ok) throw Error(path + ' ' + response.status)
  return response.json()
}

// Recompute markers and the article list together when the news preference changes.
function applyNews() {
  try { secret = localStorage.getItem('galnet.hideIntel') === '1' } catch {}
  const articles = edition?.news ?? []
  news = edition && {...edition, news: secret ? withoutIntel(articles) : articles}
  owners = Object.fromEntries(Object.entries(news?.owners ?? {}).map(([name, id]) => [plain(name), id]))
  plans = secret ? [] : news?.plans ?? []
  reports = {}
  for (const story of news?.news ?? []) {
    for (const name of sectorsOf(story)) reports[name] = (reports[name] ?? 0) + 1
  }
  hover = null
  tag()
  status()
  legend()
  details()
  redraw()
}
addEventListener('storage', event => {
  if (active && atlas && (event.key === 'galnet.hideIntel' || event.key == null)) applyNews()
})

let timer, motionTimer, reading, lastMove = 0, hadBridge = false, range = 2, lastRun = null, known = null
// What the player had discovered, so the map still has its sectors when X4 is closed. Only valid for the same save.
try { known = JSON.parse(localStorage.getItem('galnet.discovered')) } catch {}
function remember(run, survey) {
  if (!run || survey.missing.includes('space')) return
  const next = {run, sectors: survey.sectors, gates: survey.gates}, text = JSON.stringify(next)
  if (text === remember.last) return
  remember.last = text
  known = next
  try { localStorage.setItem('galnet.discovered', text) } catch {}
}
async function poll() {
  if (!active || reading) return
  clearTimeout(timer)
  const mine = reading = {}
  try {
    const frame = await get('/map/frame?hours=' + range).catch(() => null)
    if (reading !== mine) return
    const next = currentSurvey(frame?.live, frame?.news, atlas)
    const now = performance.now()
    if (live && (!next || next.session !== live.session || next.time < live.time)) {
      keys.clear()
      paths.clear()
      lastSurvey = lastMove = null
      flight = null
      following = false
      picked = null
      marks = []
      $('search').value = ''
      history.replaceState(null, '', location.pathname)
    }
    if (next) {
      hadBridge = true
      const survey = [next.surveyed.contacts, next.surveyed.own, ...next.missing].join('/')
      if (survey !== lastSurvey) {
        const span = calm.matches || !lastMove ? 0 : Math.min(1200, now - lastMove)
        paths = track(paths, next.ships, now, span)
        lastMove = now
        lastSurvey = survey
      }
    }
    live = next
    // Without the game, keep the last edition of the same save. Never switch to an unrelated one.
    const told = frame ? frame.news : edition && {...edition, stale: true}
    edition = live || !hadBridge || told?.run === lastRun ? told ?? null : null
    if (edition) lastRun = edition.run
    if (live) remember(edition?.run, live)
    seen = discovered(atlas, live ?? (edition && known?.run === edition.run ? known : null))
    if (!live && edition) {
      const here = atlas.byName.get(plain(edition.sector))
      if (here) seen.sectors.add(here.id)
    }
    index = live && mapIndex(live)
    fit(atlas, live?.stations.filter(s => !deployed(s)) ?? [])
    if (following && !object(picked?.object)) following = false
    applyNews()
  } finally {
    if (reading === mine) {
      reading = null
      timer = setTimeout(poll, document.hidden ? 30000 : !live || live.missing.length ? 1500 : 5000)
    }
  }
}
document.addEventListener('visibilitychange', () => {
  if (document.hidden) keys.clear()
  if (atlas && !document.hidden) poll()
})

function measure() {
  if (!active || !atlas) return
  const box = $('stage').getBoundingClientRect()
  if (!box.width || !box.height) return
  if (box.width === size.w && box.height === size.h && canvas.width === Math.round(box.width * (devicePixelRatio || 1))) return
  const first = !size.w
  // Keep the middle of the map in the middle.
  const [x, y] = first ? [0, 0] : toWorld(size.w / 2, size.h / 2)
  size = {w: box.width, h: box.height}
  canvas.width = Math.round(box.width * (devicePixelRatio || 1))
  canvas.height = Math.round(box.height * (devicePixelRatio || 1))
  if (first) view = wholeView()
  else if (flight) flight = null, view = picked?.sector ? sectorView(atlas.byId.get(picked.sector)) : wholeView()
  else view = centered(x, y, Math.max(view.k, limits().min))
  draw(performance.now())
}
new ResizeObserver(measure).observe($('stage'))
matchMedia('(prefers-reduced-motion:reduce)').onchange = redraw
document.fonts?.addEventListener?.('loadingdone', redraw)
// The map works without X4's icons, so neither this module nor the artwork may hold it up.
import('./icons.mjs').then(module => module.loadIcons()).then(found => {
  art = found
  if (active) { details(); redraw() }
}).catch(() => {})

let activation = 0
export function hideMap() {
  active = false
  keys.clear()
  activation++
  reading = null
  clearTimeout(timer)
  clearTimeout(motionTimer)
  motionTimer = null
  hover = press = null
  fingers.clear()
  canvas.className = ''
  tag()
  return atlas && mapPath()
}
export async function showMap(sector, hours = 2) {
  range = Number(hours) || 2
  const turn = ++activation
  active = true
  try {
    if (!atlas) atlas = openAtlas(await get('/atlas.json'))
    if (turn !== activation) return
    measure()
    await poll()
    if (turn !== activation) return
    const s = sector && atlas.byName.get(sector)
    if (s) pick({sector: s.id}, visible(s.id))
    else redraw()
  } catch (error) {
    if (turn !== activation) return
    console.error(error)
    $('notice').hidden = false
    $('notice').textContent = 'The map could not load. Return to GalNet News and try again.'
  }
}
