// Geometry and lookups for the full map. No DOM, so that Node can test it.
// World units match the galaxy panel: y points down and neighbouring clusters are 15 to 17 units apart.
// Positions inside a sector are in km with north up, and each sector is scaled to fill its own hexagon.

import {plain} from './feed.mjs'

const FILL = .8  // Share of the hexagon that a sector's contents may use. The rest holds the name.
const STRETCH = 1.6  // Stations may widen a sector's frame by this much. Beyond it they sit at the edge.
export const YOURS = 'player'

// X4 9.00 default holomap colors. Sector ownership and player relations are distinct.
const borders = {
  alliance: '#660066', antigone: '#0095ff', argon: '#0069b3', boron: '#4db5ff',
  buccaneers: '#006466', court: '#ffbf00', civilian: '#c0c0c0', criminal: '#b30000',
  fallensplit: '#ff9999', freesplit: '#ff8b00', hatikvah: '#00f9ff', holyorder: '#ff99ff',
  holyorderfanatic: '#660000', kaori: '#ffb966', khaak: '#ff00ff', loanshark: '#b38600',
  ministry: '#006600', ownerless: '#c0c0c0', paranid: '#b300b3', pioneers: '#00afb3',
  player: '#4dff4d', scaleplate: '#666600', scavenger: '#003c66', smuggler: '#b30000',
  split: '#b36100', teladi: '#b3b300', terran: '#99d5ff', trinity: '#ffccff',
  visitor: '#ffff00', yaki: '#ff4d4d', xenon: '#b30000'
}
export const territoryColor = id => borders[id] ?? '#59636c'
export function contactColor(item, factionColors = false, aboard = false) {
  if (aboard) return '#ccffcc'
  if (item.owner === YOURS || item.stance === 'own') return '#4dff4d'
  if (factionColors && borders[item.owner]) return borders[item.owner]
  if (item.stance === 'hostile' || (!item.stance && ['xenon', 'khaak'].includes(item.owner))) return '#ff0000'
  return item.stance === 'enemy' ? '#ff9999' : '#0095ff'
}

export function openAtlas({sectors, links}) {
  const byId = new Map(sectors.map(s => [s.id, {...s, base: s.extent}]))
  const near = new Map(sectors.map(s => [s.id, new Set()]))
  for (const {ends: [[a], [b]]} of links) {
    near.get(a).add(b)
    near.get(b).add(a)
  }
  const clusters = new Map()
  for (const s of sectors) clusters.set(s.cluster, [...clusters.get(s.cluster) ?? [], s])
  return {
    sectors: [...byId.values()], byId, near, links,
    byName: new Map([...byId.values()].map(s => [s.name, s])),
    // Sectors sit evenly around the middle of a shared cluster.
    clusters: [...clusters.values()].filter(c => c.length > 1).map(c => ({
      ids: c.map(s => s.id), x: c.reduce((n, s) => n + s.x, 0) / c.length, y: c.reduce((n, s) => n + s.y, 0) / c.length, r: 10}))
  }
}

/** Widen sectors to hold stations that were built outside the gates. */
export function fit(atlas, stations) {
  const reach = new Map()
  for (const s of stations) {
    const sector = atlas.byId.get(s.sector)
    if (sector) reach.set(sector.id, Math.max(reach.get(sector.id) ?? 0, Math.hypot(s.x - sector.center[0], s.y - sector.center[1])))
  }
  for (const s of atlas.sectors) s.extent = Math.min(Math.max(s.base, reach.get(s.id) ?? 0), s.base * STRETCH)
}

export const perKm = sector => sector.r * FILL / sector.extent

/** World position of a spot in a sector. Anything outside the frame is held at its edge. */
export function place(sector, x, y) {
  let dx = x - sector.center[0], dy = y - sector.center[1]
  const far = Math.hypot(dx, dy) / sector.extent
  if (far > 1.06) { dx *= 1.06 / far; dy *= 1.06 / far }
  const k = perKm(sector)
  return [sector.x + dx * k, sector.y - dy * k]
}

/** Is a world position inside a flat-topped hexagon? */
export function inside({x, y, r}, px, py) {
  const dx = Math.abs(px - x), dy = Math.abs(py - y)
  return dy <= r * .8661 && dx * .8661 + dy / 2 <= r * .8661
}
export const sectorAt = (atlas, x, y) => atlas.sectors.find(s => inside(s, x, y)) ?? null

/** Fewest sector crossings between two sectors, or null if there is no route. */
export function distance(atlas, from, to, routes = atlas.near) {
  if (!atlas.byId.has(from) || !atlas.byId.has(to)) return null
  const steps = new Map([[from, 0]])
  for (const id of steps.keys()) {
    if (id === to) return steps.get(id)
    for (const next of routes.get(id) ?? []) if (!steps.has(next)) steps.set(next, steps.get(id) + 1)
  }
  return null
}

/** Connected holdings of one faction, each with the sector nearest its middle to carry its name. Small outposts go unnamed. */
export function territories(atlas, ownerOf, least = 3) {
  const seen = new Set(), found = []
  for (const s of atlas.sectors) {
    const owner = ownerOf(s)
    if (!owner || owner === 'ownerless' || seen.has(s.id)) continue
    const group = new Set([s.id])
    for (const id of group) for (const next of atlas.near.get(id)) if (ownerOf(atlas.byId.get(next)) === owner) group.add(next)
    for (const id of group) seen.add(id)
    if (group.size < least) continue
    const held = [...group].map(id => atlas.byId.get(id))
    const x = held.reduce((n, h) => n + h.x, 0) / held.length, y = held.reduce((n, h) => n + h.y, 0) / held.length
    const far = h => Math.hypot(h.x - x, h.y - y)
    found.push({owner, size: group.size, at: held.reduce((a, b) => far(b) < far(a) ? b : a)})
  }
  return found.sort((a, b) => b.size - a.size)
}

/** Incomplete surveys grant no discoveries. A live player or own ship confirms its sector. */
export function discovered(atlas, live) {
  const sectors = new Set(live?.sectors ?? [])
  if (live?.player) sectors.add(live.player.sector)
  for (const ship of live?.ships ?? []) if (ship.owner === YOURS) sectors.add(ship.sector)
  const found = new Map()
  // One reading may be near two gates. Only reveal the closest matching placement.
  for (const [id, x, y] of live?.gates ?? []) {
    let best = null, limit = 8
    for (const gate of atlas.byId.get(id)?.gates ?? []) {
      const gap = Math.hypot(gate.x - x, gate.y - y)
      if (gap < limit) { best = gate; limit = gap }
    }
    if (best) {
      if (!found.has(id)) found.set(id, new Set())
      found.get(id).add(best.x + ',' + best.y)
    }
  }
  const gate = (id, x, y) => !!found.get(id)?.has(x + ',' + y)
  const routes = new Map([...sectors].map(id => [id, new Set()]))
  const connected = new Set()
  const links = new Set()
  for (const link of atlas.links) {
    if (!link.ends.every(([id, x, y]) => sectors.has(id) && (link.kind === 'highway' || gate(id, x, y)))) continue
    links.add(link)
    const [[a], [b]] = link.ends
    routes.get(a).add(b)
    if (link.kind !== 'highway') {
      routes.get(b).add(a)
      for (const end of link.ends) connected.add(end.join(','))
    }
  }
  return {sectors, gate, routes, links, connected: (id, x, y) => connected.has([id, x, y].join(','))}
}

// Section stamps are decimal seconds with six places. The frame clock is a double.
const STAMP_RESOLUTION = 1e-6

// /map/frame supplies only the news overlay validated for this load. The ship
// name can also be a station name. Never guess from proximity alone or carry
// an inferred ID into the next frame.
function resolvePlayerShip(survey, news, atlas) {
  const player = survey.player
  if (!player || player.id || !news?.ship || !atlas) return player
  const age = survey.time - news.time
  if (!(age >= 0 && age <= 15) || atlas.byName.get(plain(news.sector))?.id !== player.sector) return player
  const name = plain(news.ship).trim()
  if (!name || survey.missing.includes('own') || survey.missing.includes('contacts') ||
      survey.truncated?.some(key => key === 'own' || key === 'contacts')) return player
  // Player and ship surveys can straddle a five-second update. Allow a little
  // movement, but fall back to the player dot if there is no unique local match.
  const nearby = item => item.sector === player.sector && plain(item.name).trim() === name &&
    Math.hypot(item.x - player.x, item.y - player.y) <= 2
  const matches = survey.ships.filter(nearby)
  if (matches.length !== 1 || survey.stations.some(nearby)) return player
  return {...player, id: matches[0].id, name: matches[0].name}
}

// A heartbeat can remain healthy while a Mission Director survey has stopped.
// Use game time so pausing doesn't age discoveries or ships.
export function currentSurvey(frame, news, atlas) {
  if (!frame) return null
  const missing = []
  for (const [section, limit] of Object.entries({player: 15, own: 15, contacts: 15, space: 90, stations: 90})) {
    const age = frame.time - frame.surveyed[section]
    const duration = frame.performance?.sections?.[section]?.seconds ?? 0
    if (!(age >= -STAMP_RESOLUTION && Math.max(0, age) + duration <= limit)) missing.push(section)
  }
  const survey = {...frame, missing,
    player: missing.includes('player') ? null : frame.player,
    ships: frame.ships.filter(s => !missing.includes(s.owner === YOURS ? 'own' : 'contacts')),
    stations: missing.includes('stations') ? [] : frame.stations,
    sectors: missing.includes('space') ? [] : frame.sectors,
    gates: missing.includes('space') ? [] : frame.gates}
  survey.player = resolvePlayerShip(survey, news, atlas)
  return survey
}

// Only one sufficiently large sector gets local traffic. Prefer the selection while
// it is on screen, then the sector nearest the center of the viewport.
export function detailSector(shown, selected, width, height) {
  let best = null, gap = Infinity
  for (const {s, at: [x, y], r} of shown) {
    if (r < 140) continue
    if (s.id === selected) return selected
    const d = Math.hypot(x - width / 2, y - height / 2)
    if (d < gap) { best = s.id; gap = d }
  }
  return best
}

export function mapIndex(frame) {
  const bySector = new Map(), landmarks = [], yours = new Set(), byId = new Map()
  for (const item of [...frame.stations, ...frame.ships]) {
    byId.set(item.id, item)
    if (item.owner === YOURS) yours.add(item.sector)
    if (['shipyard', 'wharf', 'headquarters'].includes(item.kind)) landmarks.push(item)
    else {
      if (!bySector.has(item.sector)) bySector.set(item.sector, [])
      bySector.get(item.sector).push(item)
    }
  }
  return {bySector, landmarks, yours, byId}
}

export const SIZES = {s: 'S', m: 'M', l: 'L', xl: 'XL'}
const ROLES = {fight: 'Combat ship', trade: 'Trade ship', mine: 'Mining ship', other: 'Ship'}
const KINDS = {headquarters: 'Headquarters', shipyard: 'Shipyard', wharf: 'Wharf', equipmentdock: 'Equipment dock',
  tradestation: 'Trading station', defence: 'Defence station', piratebase: 'Pirate base', factory: 'Station',
  satellite: 'Satellite', beacon: 'Nav beacon', probe: 'Resource probe'}
export const isShip = item => 'size' in item
export const describe = item => isShip(item) ? (ROLES[item.role] ?? ROLES.other) + ', size ' + (SIZES[item.size] ?? '?') : KINDS[item.kind] ?? 'Station'
export const deployed = item => ['satellite', 'beacon', 'probe'].includes(item.kind)

/** The player's ships by fleet: each leader with everyone who follows it, however indirectly. */
export function fleets(ships) {
  const mine = new Map(ships.filter(s => s.owner === YOURS).map(s => [s.id, s]))
  const lead = ship => {
    const seen = new Set()
    while (mine.has(ship.leader) && !seen.has(ship.id)) { seen.add(ship.id); ship = mine.get(ship.leader) }
    return ship
  }
  const groups = new Map()
  for (const ship of mine.values()) {
    const top = lead(ship)
    if (!groups.has(top.id)) groups.set(top.id, {lead: top, wing: []})
    if (top !== ship) groups.get(top.id).wing.push(ship)
  }
  return [...groups.values()].sort((a, b) => b.wing.length - a.wing.length || rank(b.lead) - rank(a.lead) || a.lead.name.localeCompare(b.lead.name))
}
const rank = ship => Object.keys(SIZES).indexOf(ship.size)

/** Ship counts by owner, largest first. */
export function strength(ships) {
  const sides = {}
  for (const s of ships) (sides[s.owner] ??= {owner: s.owner, ships: 0, armed: 0}, sides[s.owner].ships++, s.role === 'fight' && sides[s.owner].armed++)
  return Object.values(sides).sort((a, b) => (b.owner === YOURS) - (a.owner === YOURS) || b.ships - a.ships)
}

/** Sectors, ships and stations whose name or code matches. Names that start with the text come first. */
export function search(text, atlas, live, visible = () => true, limit = 30) {
  const want = text.trim().toLowerCase()
  if (!want) return []
  const pool = [...atlas.sectors.filter(s => visible(s.id)).map(item => ({type: 'sector', item})),
    ...[...live?.stations ?? [], ...live?.ships ?? []].filter(i => atlas.byId.has(i.sector) && visible(i.sector)).map(item => ({type: 'object', item}))]
  return pool.map(entry => {
    const name = entry.item.name.toLowerCase()
    const code = entry.type === 'object' ? entry.item.id.toLowerCase() : ''
    const score = name.startsWith(want) || code.startsWith(want) ? 0 : name.includes(' ' + want) ? 1 : name.includes(want) ? 2 : 3
    return {...entry, score: score * 4 + (entry.type === 'sector' ? 0 : entry.item.owner === YOURS ? 1 : 2)}
  }).filter(e => e.score < 12).sort((a, b) => a.score - b.score || a.item.name.localeCompare(b.item.name)).slice(0, limit)
}

/** Move ships smoothly between readings. A ship that changed sector or jumped appears at its new place. */
export function track(paths, ships, now, span) {
  const next = new Map()
  for (const s of ships) {
    const old = paths.get(s.id)
    if (!old || old.sector !== s.sector || Math.hypot(s.x - old.to[0], s.y - old.to[1]) > 60) {
      next.set(s.id, {sector: s.sector, from: [s.x, s.y], to: [s.x, s.y], start: now, span: 0, heading: old?.heading ?? null})
      continue
    }
    const from = along(old, now), moved = Math.hypot(s.x - old.to[0], s.y - old.to[1])
    next.set(s.id, moved < .05 ? {...old}
      : {sector: s.sector, from, to: [s.x, s.y], start: now, span, heading: Math.atan2(s.x - old.to[0], s.y - old.to[1])})
  }
  return next
}
export function along(path, now) {
  const t = path.span ? Math.min(1, Math.max(0, (now - path.start) / path.span)) : 1
  return [path.from[0] + (path.to[0] - path.from[0]) * t, path.from[1] + (path.to[1] - path.from[1]) * t]
}

/** Pan at a constant screen speed regardless of zoom, frame rate or keyboard repeat. */
export function panKeys() {
  const held = new Set()
  let last
  return {
    press(event) {
      const key = event.key.toLowerCase()
      if (!['w', 'a', 's', 'd'].includes(key) || event.ctrlKey || event.metaKey || event.altKey ||
          event.isComposing || event.defaultPrevented || event.repeat || held.has(key)) return false
      if (!held.size) last = null
      held.add(key)
      return true
    },
    release(event, now) {
      if (!held.delete(event.key.toLowerCase())) return false
      // Opposite keys can leave the camera idle for several seconds.
      last = now
      return held.size > 0
    },
    clear() { held.clear() },
    move(view, now) {
      if (!held.size) return view
      const x = held.has('d') - held.has('a'), y = held.has('s') - held.has('w')
      // Give short taps a visible step. Limit the jump after a delayed frame.
      const pixels = last === null ? 12 : Math.max(0, Math.min(50, now - last)) * .6
      last = now
      if (!x && !y) return view
      const step = pixels / (view.k * Math.hypot(x, y))
      return {...view, x: view.x + x * step, y: view.y + y * step}
    }
  }
}

/** Zoom so that the world point under the pointer stays there. */
export function zoomAt(view, factor, px, py, min, max) {
  const k = Math.min(max, Math.max(min, view.k * factor))
  return {k, x: view.x + px / view.k - px / k, y: view.y + py / view.k - py / k}
}

/** A round distance in km whose bar is at most `width` pixels long. */
export function scaleBar(pixelsPerKm, width) {
  const most = width / pixelsPerKm
  const power = 10 ** Math.floor(Math.log10(most))
  const km = [5, 2, 1].map(n => n * power).find(n => n <= most) ?? power
  return {km, pixels: km * pixelsPerKm}
}
