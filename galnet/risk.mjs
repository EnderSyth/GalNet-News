// The Trade risk panel. It shares the news column with the reports and the Losses panel.
import {blocs, clock, color, compact, demo, fullName, plain, shortName, span} from './feed.mjs'

const RANKS = {risk: 'By risk', count: 'By losses'}
const VIEWS = {sector: 'Sectors', attacker: 'Attackers', ware: 'Cargo'}
const count = (n, one, many = one + 's') => n.toLocaleString('en-US') + ' ' + (n === 1 ? one : many)
const add = (table, key, n) => table.set(key, (table.get(key) ?? 0) + n)
const sorted = table => [...table].sort((a, b) => b[1] - a[1] || String(a[0]).localeCompare(String(b[0])))
const name = id => id === 'player' ? 'You' : shortName(id)
export const times = rating => (rating >= 10 ? Math.round(rating) : rating) + '×'

function tally() {
  return {count: 0, credits: 0, unpriced: 0, laden: 0, cargo: 0, owners: new Map(), attackers: new Map(), sectors: new Map()}
}
function include(total, group) {
  for (const key of ['count', 'credits', 'unpriced', 'laden', 'cargo']) total[key] += group[key]
  add(total.owners, group.owner, group.count)
  add(total.attackers, group.attacker, group.count)
  add(total.sectors, plain(group.sector), group.count)
}

// A faction channel means that faction's ships. Ratings always describe all civilian
// shipping, because a single faction loses too few ships for a rate of its own.
export function riskSummary(risk, {channel, sector, rank}) {
  const total = tally(), places = new Map(), attackers = new Map(), wares = new Map()
  const traffic = Object.fromEntries(Object.entries(risk.traffic.sectors).map(([id, t]) => [plain(id), t]))
  const bucket = (table, id) => table.get(id) ?? table.set(id, {id, ...tally()}).get(id)
  for (const group of risk.groups) {
    if (channel && group.owner !== channel) continue
    const place = plain(group.sector)
    include(bucket(places, place), group)
    if (sector && place !== sector) continue
    include(total, group)
    include(bucket(attackers, group.attacker), group)
  }
  for (const load of risk.cargo) {
    if (channel && load.owner !== channel || sector && plain(load.sector) !== sector) continue
    const ware = wares.get(load.ware) ?? wares.set(load.ware, {id: load.ware, ships: 0, amount: 0, credits: 0}).get(load.ware)
    for (const key of ['ships', 'amount', 'credits']) ware[key] += load[key]
  }
  const byRisk = rank === 'risk' && risk.traffic.ready
  const sectors = [...places.values()].map(p => ({...p, ...traffic[p.id]})).sort((a, b) =>
    (byRisk ? (b.rating ?? 0) - (a.rating ?? 0) : 0) || b.count - a.count || b.credits - a.credits || a.id.localeCompare(b.id))
  const size = row => byRisk ? row.rating ?? 0 : row.count
  return {total, byRisk, sectors, size, peak: Math.max(1, ...sectors.map(size)),
    attackers: [...attackers.values()].sort((a, b) => b.count - a.count || a.id.localeCompare(b.id)),
    wares: [...wares.values()].sort((a, b) => b.credits - a.credits || String(a.id).localeCompare(String(b.id)))}
}

// What the map says about a sector. The circle follows the ranking and the color is the main attacker.
export function riskReading(row, summary) {
  const [[foe, n]] = sorted(row.attackers)
  const main = n * 2 > row.count ? foe : null
  const size = summary.size(row)
  // An unrated sector still lost ships, so it keeps the smallest circle.
  return {size: Math.max(.001, size / summary.peak), id: main ?? 'mixed',
    text: count(row.count, 'civilian ship') + ' lost' + (main ? ', mostly to ' + fullName(main) : '') +
      (row.rating ? ', ' + times(row.rating) + ' the average risk' : '')}
}

// Property totals are from the ownership sweep. Role counts are observations from a
// separate pass and need not agree. Only the loss ledger can establish a personal loss.
const signals = {
  hit: ['Recently hit', '#ff7781'], hostile: ['Hostile presence', '#ffad66'],
  trade: ['Trade warning', '#f3d56c'], history: ['Past activity', '#85bafa'],
  unknown: ['Limited data', '#a5b0c5'], property: ['Your holdings and location', '#7be495']
}
const sum = table => Object.values(table).reduce((a, b) => a + b, 0)
const combine = (rows, key) => rows.reduce((n, row) => n + row[key], 0)
const units = (ships, stations) => [ships && count(ships, 'ship'), stations && count(stations, 'station')].filter(Boolean).join(' · ')
const losses = row => row.lost ? count(row.lost, 'loss', 'losses') + (row.credits
  ? ' · ' + (row.unpriced ? 'at least ' : '') + compact(row.credits) : ' · value unknown') : 'No confirmed losses'
const attackers = table => sorted(new Map(Object.entries(table))).map(([id, n]) => n + ' ' + name(id)).join(', ')

export function empireSummary(personal, sector = '') {
  const rows = personal.sectors.map(source => {
    // A disconnected page may still have the last successful response in memory.
    const s = personal.stale ? {...source, hits: [], there: {}, roles: {}, traders: 0, fresh: false} : source
    const holdings = s.ships + s.stations
    const warships = sum(s.there), destroyed = sum(s.kills)
    const uncertain = !s.fresh || personal.stamp == null || !personal.inventory
    const recentTrade = s.lastTradeLoss != null && personal.time - s.lastTradeLoss <= 3600
    const signal = s.hits.length ? 'hit' : warships ? 'hostile'
      : s.ships && s.traders && recentTrade ? 'trade' : uncertain ? 'unknown'
      : s.lost || destroyed ? 'history' : 'property'
    return {...s, id: plain(s.name), holdings, warships, destroyed, signal, provisional: !personal.inventory}
  })
  const relevant = rows.filter(r => r.here || r.holdings || r.lost || r.hits.length)
  const selected = sector ? rows.filter(r => r.id === sector) : relevant
  const total = Object.fromEntries(['ships', 'stations', 'lost', 'credits', 'unpriced'].map(k => [k, combine(selected, k)]))
  const groups = Object.keys(signals).map(key => [key, relevant.filter(r => r.signal === key)
    .sort((a, b) => b.lost - a.lost || b.warships - a.warships || b.holdings - a.holdings || a.id.localeCompare(b.id))])
    .filter(([, list]) => list.length)
  return {rows: relevant, selected, groups, total, peak: Math.max(1, ...relevant.map(r => r.holdings))}
}

export function empireFacts(row) {
  const facts = []
  if (row.hits.length) facts.push(count(row.hits.length, 'asset') + ' hit · latest at ' + clock(row.hits[0].time))
  if (row.warships) facts.push(attackers(row.there) + ' ' + (row.warships === 1 ? 'warship' : 'warships') + ' seen at ' + clock(row.observed))
  if (row.enemy) facts.push('Hostile territory')
  if (row.fresh && row.surveyedShips !== row.ships) facts.push(row.surveyedShips
    ? 'Fleet survey classified ' + count(row.surveyedShips, 'ship') : 'Ship roles unavailable')
  if (row.destroyed) facts.push('Other factions lost ' + count(row.destroyed, 'civilian ship') + ' to ' +
    Object.keys(row.kills).map(name).join(', ') + (row.lastTradeLoss != null ? ' · latest at ' + clock(row.lastTradeLoss) : ''))
  if (row.lost) facts.push('Your losses · ' + losses(row))
  return facts
}

export function empireReading(row, summary) {
  const [label, tint] = signals[row.signal]
  return {size: Math.max(.06, row.holdings / summary.peak), tint, id: 'player',
    text: [label, units(row.ships, row.stations), ...empireFacts(row)].filter(Boolean).join(' · ')}
}

export function coverage(traffic, hours) {
  const seconds = Number(hours) * 3600
  const minutes = Math.floor(Math.min(traffic.covered, seconds) / 60)
  return 'Traffic sampled for ' + minutes + ' of ' + seconds / 60 + ' min'
}

export function riskStories(stories, channel, sector) {
  return stories.filter(s => (!sector || plain(s.location) === sector) && (!channel || s.facts.lossesByOwner?.[channel]))
    .sort((a, b) => b.time - a.time).slice(0, 5)
}

// Say what a rating rests on, or why there is none.
export function ratingNote(row, traffic) {
  if (row.rating) {
    return times(row.rating) + ' the average risk per ship, from ' + count(row.seen, 'loss', 'losses') + ' since ' + clock(traffic.since) + '.'
  }
  return traffic.ready ? 'Too few losses since ' + clock(traffic.since) + ' to rate.' : 'Not rated yet. Traffic is still being measured.'
}
export const presence = row => row.present === undefined ? null
  : row.present < .5 ? 'rarely any ships there' : 'about ' + count(Math.round(row.present), 'ship') + ' there at a time'

export function riskPanel({$, el, button, hex, changed, state, render, storyRow, about}) {
  let summary = null, empire = null, scroll = 0
  // My Empire is a page of its own that shares this panel.
  const viewed = () => state.layer === 'empire' ? 'empire' : state.riskView
  for (const [view, label] of Object.entries(VIEWS)) {
    const node = button('', () => { state.riskView = view; $('riskList').scrollTop = 0; render() }, label)
    node.dataset.view = view
    $('riskViews').append(node)
  }
  $('riskRank').append(...Object.entries(RANKS).map(([value, label]) => {
    const node = el('option', '', label)
    node.value = value
    return node
  }))
  $('riskRank').onchange = () => { state.riskRank = $('riskRank').value; render() }

  function filter(sector) {
    if (!state.riskSector) scroll = $('riskList').scrollTop
    state.riskSector = state.riskSector === sector ? '' : sector
    render()
    $('riskList').scrollTop = state.riskSector ? 0 : scroll
    if (matchMedia('(max-width:900px)').matches) $('tools').scrollIntoView()
  }

  // The bar is split by attacker. Three colors stay readable at this width.
  function bar(width, parts) {
    const track = el('span', 'riskTrack')
    const all = parts.reduce((sum, [, n]) => sum + n, 0)
    const shown = parts.slice(0, 3), rest = parts.slice(3).reduce((sum, [, n]) => sum + n, 0)
    if (rest) shown.push([null, rest])
    for (const [id, n] of shown) {
      const part = el('i')
      part.style.width = 100 * width * n / all + '%'
      part.style.background = id ? color(id) : '#6b7f97'
      part.title = (id ? fullName(id) : 'Others') + ' · ' + count(n, 'ship')
      track.append(part)
    }
    return track
  }
  const people = (table, limit = 4) => {
    const all = sorted(table), shown = all.slice(0, limit).map(([id, n]) => name(id) + ' ' + n)
    return shown.join(', ') + (all.length > limit ? ' and ' + (all.length - limit) + ' more' : '')
  }
  const worth = row => row.credits ? (row.unpriced ? 'at least ' : '') + compact(row.credits) : 'value unknown'

  function sectorRow(row) {
    const value = summary.byRisk ? row.rating ? el('span', '', times(row.rating), el('small', '', ' average risk')) : el('small', '', 'Not rated') : row.count.toLocaleString('en-US')
    const facts = [summary.byRisk ? row.count.toLocaleString('en-US') + ' lost' : row.rating && times(row.rating) + ' average risk', presence(row)].filter(Boolean).join(' · ')
    const node = button('riskRow', () => filter(row.id), el('span', 'riskName', row.id), el('span', 'riskValue', value),
      summary.size(row) ? bar(summary.size(row) / summary.peak, sorted(row.attackers)) : null, el('span', 'riskFacts', facts))
    node.dataset.key = row.id
    node.title = ratingNote(row, data.risk.traffic)
    return node
  }

  function sectorDetail(row) {
    const {traffic, shortages} = data.risk
    const line = (label, ...value) => [el('dt', '', label), el('dd', '', ...value)]
    const near = Object.entries(shortages).find(([id]) => plain(id) === row.id)?.[1] ?? []
    return el('dl', 'riskDetail',
      ...line('Risk', ratingNote(row, traffic)),
      ...line('Attackers', people(row.attackers)),
      ...line('Victims', people(row.owners)),
      ...line('Hulls lost', worth(row)),
      ...(row.cargo ? line('Cargo lost', 'At least ' + compact(row.cargo) + ' on ' + count(row.laden, 'ship')) : []),
      ...(near.length ? line('Shortages within a jump', near.map(([ware, credits]) => ware + ' ' + compact(credits)).join(', ')) : []))
  }

  function attackerRow(row, peak) {
    const places = sorted(row.sectors)
    const node = el('div', 'riskRow', el('span', 'riskName', hex(color(row.id)), row.id === 'player' ? 'You' : fullName(row.id)),
      el('span', 'riskValue', row.count.toLocaleString('en-US')), bar(row.count / peak, [[row.id, row.count]]),
      el('span', 'riskFacts', (state.riskSector ? '' : 'Worst in ' + places[0][0] + ' (' + places[0][1] + ') · ') + worth(row)))
    node.title = 'Victims: ' + people(row.owners, 8)
    return node
  }

  function wareRow(row, peak) {
    const track = el('span', 'riskTrack'), fill = el('i')
    fill.style.width = 100 * row.credits / peak + '%'
    fill.style.background = '#8196ad'
    track.append(fill)
    return el('div', 'riskRow', el('span', 'riskName', row.id ?? 'Unidentified cargo'), el('span', 'riskValue', compact(row.credits)), track,
      el('span', 'riskFacts', (row.amount ? row.amount.toLocaleString('en-US') + ' units on ' : 'On ') + count(row.ships, 'ship')))
  }

  function empireRow(row) {
    const [label, tint] = signals[row.signal]
    const node = button('riskRow empireRow', () => filter(row.id),
      el('span', 'riskName', row.id, row.here ? el('small', 'empireHere', 'You') : null),
      el('span', 'riskValue', row.provisional ? row.ships ? count(row.ships, 'ship') + ' surveyed' : 'Awaiting counts'
        : units(row.ships, row.stations) || 'No holdings recorded'),
      ...empireFacts(row).map(text => el('span', 'riskFacts', text)))
    node.dataset.key = row.id
    node.style.setProperty('--signal', tint)
    node.setAttribute('aria-label', [label, row.id, units(row.ships, row.stations), ...empireFacts(row)].join(' · '))
    return node
  }

  function empireDetail(row, personal) {
    const line = (label, value) => [el('dt', '', label), el('dd', '', value)]
    const roles = {fight: 'combat', trade: 'trade', mine: 'mining', salvage: 'salvage', build: 'construction', auxiliary: 'support', other: 'other'}
    const ships = Object.entries(row.roles).map(([key, n]) => n + ' ' + roles[key]).join(', ')
    const mismatch = personal.inventory && row.fresh && row.surveyedShips !== row.ships
    const patrols = Object.entries(row.there).map(([id, n]) => count(n, fullName(id) + ' warship') +
      (personal.foes[id] === 'warships' ? ' (targets military ships)' : '')).join(', ')
    const attacker = id => ['unknown', 'ownerless'].includes(id) ? 'attacker unknown' : fullName(id)
    return el('dl', 'riskDetail empireDetail',
      ...line('Control', row.owner ? fullName(row.owner) : 'Unknown'),
      ...line('Fleet survey', row.fresh ? clock(row.observed) + ' · ' + (ships || 'No player ships seen') :
        row.observed == null ? 'No reading' : 'Outdated · ' + clock(row.observed)),
      ...(mismatch ? line('Counts differ', 'The ownership sweep counted ' + count(row.ships, 'ship') +
        '. The separate fleet survey classified ' + row.surveyedShips + '. Location and docking status are unknown.') : []),
      ...line('Hostiles', !row.fresh || personal.stamp == null ? 'Unknown' : patrols || 'None identified in this survey'),
      ...(row.warships ? line('Proximity', 'Same sector. Distance and targets are unknown.') : []),
      ...row.hits.flatMap(hit => line('Hit · ' + clock(hit.time), (hit.name || hit.asset) + ' (' + hit.code + ') · ' + attacker(hit.attacker))),
      ...row.losses.flatMap(loss => line('Lost · ' + clock(loss.time), (loss.model || loss.asset) + ' (' + loss.code + ') · ' +
        attacker(loss.attacker) + ' · ' + (loss.credits ? compact(loss.credits) : 'value unknown'))),
      ...(row.destroyed ? line('Other losses', 'Civilian ships destroyed by ' + people(new Map(Object.entries(row.kills)))) : []))
  }

  function drawEmpire(sector) {
    const personal = data.stale ? {...data.risk.personal, stale: true} : data.risk.personal
    if (!personal || personal.inventory == null) {
      $('riskSummary').replaceChildren(el('p', '', 'Waiting for My Empire data from the companion.'))
      return []
    }
    empire = empireSummary(personal, sector)
    const {total, selected, groups} = empire
    const scope = el('div', 'riskScope', personal.stale ? 'Feed offline · last known' : personal.surveyed == null ? 'Awaiting fleet survey'
      : 'Fleet survey ' + clock(personal.surveyed))
    const standings = personal.stamp == null ? 'Standings unavailable' :
      'Standings from save ' + clock(personal.stamp) + (personal.standingsOld ? ' · may have changed' : '')
    const holdings = units(total.ships, total.stations)
    const counts = personal.inventory ? holdings || 'No property recorded' :
      (holdings ? holdings + ' in fleet survey · ' : '') + 'Awaiting property counts'
    const recent = selected.reduce((n, row) => n + row.hits.length, 0)
    const header = [scope, el('h3', 'empireTitle', recent ? count(recent, 'asset') + ' recently hit' : losses(total)),
      ...(recent ? [el('p', '', losses(total))] : []),
      el('p', 'empireHoldings', counts), el('p', personal.standingsOld || personal.stamp == null ? 'oldIntel' : '', standings)]
    if (data.risk.first > data.time - Number(state.hours) * 3600) header.push(el('p', '', 'Loss records begin at ' + clock(data.risk.first)))
    $('riskSummary').replaceChildren(...header, about('empire', 'Select a sector for ship roles and your loss records.',
      'Sightings cover the whole sector. Distance and targets are unknown. Hits cover the last two minutes.') ?? '')
    if (sector) {
      const [row] = selected
      return row ? [el('h4', 'riskGroup', signals[row.signal][0]), empireRow(row), empireDetail(row, personal)]
        : [el('p', 'lossEmpty', 'No player property or incidents recorded here.')]
    }
    if (!groups.length) return [el('p', 'lossEmpty', 'No property or personal incidents recorded yet.')]
    return groups.flatMap(([signal, rows]) => [el('h4', 'riskGroup', signals[signal][0]), ...rows.map(empireRow)])
  }

  let data = null
  function draw(next) {
    data = next
    const {channel, hours, riskSector: sector, riskRank: rank} = state, view = viewed()
    for (const node of $('riskViews').children) node.setAttribute('aria-pressed', node.dataset.view === view)
    const personal = view === 'empire'
    $('riskViews').hidden = personal
    $('riskHead').textContent = personal ? 'Local trade warnings' : 'Trade warnings'
    const ready = !!data.risk?.traffic.ready
    $('riskRank').hidden = view !== 'sector' || !ready || !!sector
    if (!data.risk) {
      summary = empire = null
      $('riskStories').replaceChildren()
      changed('riskStories', null)
      if (!changed('risk', data === demo)) return
      $('riskSummary').replaceChildren(el('p', 'lossEmpty', data === demo ? 'Trade risk needs a live game.' : 'Waiting for trade data…'))
      return $('riskList').replaceChildren()
    }
    if (changed('risk', [data.run, data.stale, hours, data.risk, channel, sector, rank, view])) {
      summary = riskSummary(data.risk, {channel, sector, rank})
      empire = null
      const {total, sectors, attackers, wares} = summary
      const list = $('riskList')
      const focused = list.contains(document.activeElement) && document.activeElement.dataset.key
      const start = data.time - Number(hours) * 3600, since = clock(data.risk.traffic.since)
      const parts = [], more = about('risk', ready && '1× is the average risk for a civilian ship in the galaxy. 10× means that ships there are destroyed ten times as often, measured since ' + since + '.',
        'Bars show who attacked.', coverage(data.risk.traffic, hours) + '.', channel && 'Ratings cover the civilian ships of all factions.')
      if (data.risk.first > start) parts.push(el('div', 'riskScope', 'Records start ' + clock(data.risk.first)))
      if (total.count) {
        const [[foe, n]] = sorted(total.attackers)
        parts.push(el('h3', '', count(total.count, 'ship') + ' lost'), el('p', '', worth(total)[0].toUpperCase() + worth(total).slice(1) +
          ' of hulls' + (total.cargo ? ' and at least ' + compact(total.cargo) + ' of cargo' : '')),
          el('p', '', (n * 2 > total.count ? 'Most fell to ' : 'The main attacker was ') + (foe === 'player' ? 'you' : fullName(foe)) + ' (' + n + ')'))
      }
      $('riskSummary').replaceChildren(...parts, more)
      let rows
      if (personal) rows = drawEmpire(sector)
      else if (view === 'attacker') rows = attackers.map(row => attackerRow(row, attackers[0].count))
      else if (view === 'ware') {
        rows = wares.map(row => wareRow(row, wares[0].credits))
        if (total.count) rows.push(el('p', 'riskNote', total.laden ? 'Cargo is known for ' + total.laden + ' of ' + count(total.count, 'ship') +
          ', and only the most valuable ware on each.' : 'No cargo was recorded on these ships.'))
      } else if (sector) rows = sectors.filter(row => row.id === sector).flatMap(row => [sectorRow(row), sectorDetail(row)])
      else {
        rows = sectors.map(sectorRow)
        if (rows.length && !ready) rows.push(el('p', 'riskNote', 'Risk ratings appear after 15 minutes of traffic surveys.'))
      }
      if (!total.count && !personal) rows = [el('p', 'lossEmpty', 'No civilian ships lost here in ' + span(hours) + '.')]
      list.replaceChildren(...rows)
      if (focused) [...list.querySelectorAll('button')].find(b => b.dataset.key === focused)?.focus({preventScroll: true})
    }
    const local = new Set(empire?.rows.map(r => r.id))
    const pool = (data.riskReports ?? []).filter(s => !personal || sector || local.has(plain(s.location)))
    const faction = personal ? '' : channel
    const stories = riskStories(pool, faction, sector)
    $('riskHead').hidden = $('riskStories').hidden = personal && !stories.length
    if (!changed('riskStories', [stories, faction, sector, view])) return
    $('riskStories').replaceChildren(...(stories.length ? stories.map(item => storyRow(item, {
      detail: count(faction ? item.facts.lossesByOwner[faction].ships : item.facts.ships,
        faction ? blocs[faction][0] + ' ship' : personal ? 'civilian ship' : 'ship')}))
      : [el('p', 'lossEmpty', 'No trade warnings here in ' + span(hours) + '.')]))
  }

  return {
    draw, filter,
    // Readings follow the panel, so the map always matches the list beside it.
    reading(sector) {
      if (viewed() === 'empire') {
        const row = empire?.rows.find(r => r.id === sector)
        return row ? empireReading(row, empire) : null
      }
      const row = summary?.sectors.find(r => r.id === sector)
      return row ? riskReading(row, summary) : null
    },
    key: () => viewed() === 'empire' ? ['empire', empire?.rows]
      : summary && [state.riskRank, state.riskSector, summary.sectors.map(r => [r.id, r.count, r.rating, [...r.attackers]])],
    hint: () => !summary ? 'Waiting for trade data.'
      : viewed() === 'empire' ? 'Circle size shows holdings. Red for recent hits, orange for hostiles, yellow for trade warnings.'
      : !summary.sectors.length ? 'No civilian ships lost in ' + span(state.hours) + '.'
      : 'Larger circles mean ' + (summary.byRisk ? 'more risk per ship' : 'more civilian ships lost') + '. Color shows the main attacker. Select a sector to filter.'
  }
}
