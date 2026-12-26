// The Trade risk page and My Empire.
import {clock, color, compact, demo, fullName, plain, shortName, span} from './feed.mjs'

const RANKS = {risk: 'Risk', count: 'Ships lost'}
const VIEWS = {sector: 'By sector', attacker: 'By attacker', ware: 'By cargo'}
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

// What needs a look now, and everything else.
const URGENT = ['hit', 'hostile', 'trade']

export function riskPanel({$, el, button, hex, changed, state, render, storyRow, openAt, pickSector, write, narrow, picked, pick, who, bar, meter, link, links, section, gauge, rows, facts}) {
  let summary = null, empire = null, focus = ''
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

  let above = 0
  function filter(sector) {
    // My Empire opens the row of a sector with property. Everywhere else the list gets shorter.
    if (viewed() === 'empire') {
      if (empire?.rows.some(r => r.id === sector)) return pick('empire', sector, state.picks.empire === sector)
      return pickSector(sector)
    }
    if (!state.riskSector) above = $('riskList').scrollTop
    state.riskSector = state.riskSector === sector ? '' : sector
    render()
    $('riskList').scrollTop = state.riskSector ? 0 : above
  }

  const muted = text => el('span', 'muted', text)
  const short = n => compact(n).replace(' Cr', '')
  const worth = row => row.credits ? (row.unpriced ? 'at least ' : '') + compact(row.credits) : 'value unknown'
  const priced = row => row.credits ? (row.unpriced ? '≥ ' : '') + short(row.credits) : 'Unknown'
  // The bar is split by attacker. Three colors stay readable at this width.
  function split(width, table) {
    const parts = sorted(table), all = parts.reduce((n, [, m]) => n + m, 0), shown = parts.slice(0, 3), rest = parts.slice(3).reduce((n, [, m]) => n + m, 0)
    if (rest) shown.push([null, rest])
    return bar(shown.map(([id, n]) => [width * n / all, id ? color(id) : '#6b7f97', (id ? fullName(id) : 'Others') + ' · ' + count(n, 'ship')]))
  }
  // A short ranking of factions, sectors or wares in the details.
  function ranking(heading, table, {tint = color, label = id => who(id, name(id)), format = n => n.toLocaleString('en-US'), limit = 6} = {}) {
    const all = sorted(table)
    if (!all.length) return null
    return section(heading, rows(all.slice(0, limit).map(([id, n]) => gauge(label(id), n / all[0][1], format(n), tint(id)))),
      all.length > limit ? el('p', 'fine', 'And ' + (all.length - limit) + ' more.') : null)
  }
  const place = id => link(id, () => filter(id), 'sector/' + id)
  const stories = list => list.length ? el('div', 'stories', ...list) : null

  function sectorPage(sectors, sector, ready) {
    const list = sector ? sectors.filter(row => row.id === sector) : sectors, id = picked('risk', list.map(row => row.id)), open = list.find(row => row.id === id)
    focus = id ?? sector
    const {traffic, shortages} = data.risk
    const near = open && (Object.entries(shortages).find(([other]) => plain(other) === id)?.[1] ?? [])
    return {columns: [{name: 'Sector', width: 'minmax(0,1.3fr)', cls: 'name'}, {name: summary.byRisk ? 'Risk per ship' : 'Ships lost', width: 'minmax(0,1.6fr)', cls: 'val'},
        summary.byRisk ? {name: 'Ships lost', width: '5.4rem', cls: 'r'} : {name: 'Risk', width: '5.4rem', cls: 'r'}, {name: 'Main attacker', width: 'minmax(0,1fr)'}, {name: 'Hulls lost, Cr', width: '6.6rem', cls: 'r opt'}, {name: 'Ships there', width: '6rem', cls: 'r opt'}],
      rows: list.map(row => {
        const [[foe]] = sorted(row.attackers), lost = row.count.toLocaleString('en-US'), rate = row.rating ? times(row.rating) : muted('Not rated')
        return {key: row.id, open: row === open, pick: () => pick('risk', row.id, row === open), title: ratingNote(row, traffic),
          cells: [row.id, el('span', 'meter', el('b', '', summary.byRisk ? rate : lost), split(summary.size(row) / summary.peak, row.attackers)),
            summary.byRisk ? lost : rate, who(foe, name(foe)), priced(row), row.present === undefined ? muted('–') : row.present < .5 ? 'Rarely any' : 'About ' + Math.round(row.present)],
          note: [lost + ' lost', summary.byRisk ? 'mostly to ' + name(foe) : row.rating && times(row.rating) + ' the average risk'].filter(Boolean).join(' · ')}
      }),
      body: list.length && !ready ? [el('p', 'fine', 'Risk ratings appear after 15 minutes of traffic surveys.')] : [],
      ...(open && {top: [el('h1', '', open.id), el('p', 'text', ratingNote(open, traffic))], rest: [
        facts([['Hulls lost', worth(open)], open.cargo && ['Cargo lost', 'At least ' + compact(open.cargo) + ' on ' + count(open.laden, 'ship')], ['Traffic', presence(open)]]),
        ranking('Who attacks', open.attackers), ranking('Who loses ships', open.owners),
        near.length ? ranking('Shortages within a jump', new Map(near), {tint: () => '#ffca65', label: ware => ware, format: short}) : null]})}
  }

  function attackerPage(attackers) {
    const id = picked('attacker', attackers.map(row => row.id)), open = attackers.find(row => row.id === id), peak = attackers[0]?.count
    return {columns: [{name: 'Attacker', width: 'minmax(0,1.3fr)', cls: 'name'}, {name: 'Ships destroyed', width: 'minmax(0,1.6fr)', cls: 'val'}, {name: 'Worst in', width: 'minmax(0,1.2fr)', cls: 'wrap'}, {name: 'Hulls lost, Cr', width: '6.6rem', cls: 'r'}],
      rows: attackers.map(row => {
        const [[worst, n]] = sorted(row.sectors)
        return {key: row.id, open: row === open, pick: () => pick('attacker', row.id, row === open),
          cells: [who(row.id, row.id === 'player' ? 'You' : fullName(row.id)), meter(row.count.toLocaleString('en-US'), row.count / peak, color(row.id)), [worst + ' ', muted('· ' + n)], priced(row)],
          note: 'Worst in ' + worst + ' (' + n + ') · ' + worth(row)}
      }),
      ...(open && {top: [el('p', 'kicker', who(id, id === 'player' ? 'You' : fullName(id))), el('h1', '', count(open.count, 'civilian ship') + ' destroyed'), el('p', 'text', worth(open)[0].toUpperCase() + worth(open).slice(1) + ' of hulls.')],
        rest: [ranking('Where', open.sectors, {tint: () => color(id), label: place}), ranking('Whose ships', open.owners)]})}
  }

  function cargoPage(wares, total) {
    const peak = wares[0]?.credits || 1
    return {columns: [{name: 'Cargo', width: 'minmax(0,1.5fr)', cls: 'name'}, {name: 'Lost, Cr', width: 'minmax(0,1.8fr)', cls: 'val'}, {name: 'Units', width: '7rem', cls: 'r'}, {name: 'Ships', width: '5rem', cls: 'r'}],
      rows: wares.map(row => ({key: 'ware/' + row.id, cells: [row.id ?? 'Unidentified cargo', meter(short(row.credits), row.credits / peak, '#8196ad'), row.amount ? row.amount.toLocaleString('en-US') : muted('–'), String(row.ships)],
        note: (row.amount ? row.amount.toLocaleString('en-US') + ' units on ' : 'On ') + count(row.ships, 'ship')})),
      body: total.count ? [el('p', 'fine', total.laden ? 'Cargo is known for ' + total.laden + ' of ' + count(total.count, 'ship') +
        ', and only the most valuable ware on each.' : 'No cargo was recorded on these ships.')] : []}
  }

  function empireDetail(row, personal, warnings) {
    const roles = {fight: 'combat', trade: 'trade', mine: 'mining', salvage: 'salvage', build: 'construction', auxiliary: 'support', other: 'other'}
    const ships = Object.entries(row.roles).map(([key, n]) => n + ' ' + roles[key]).join(', ')
    const mismatch = personal.inventory && row.fresh && row.surveyedShips !== row.ships
    const patrols = Object.entries(row.there).map(([id, n]) => count(n, fullName(id) + ' warship') +
      (personal.foes[id] === 'warships' ? ' (targets military ships)' : '')).join(', ')
    const attacker = id => ['unknown', 'ownerless'].includes(id) ? 'attacker unknown' : fullName(id)
    const events = [...row.hits.map(hit => [hit.time, 'Hit: ' + (hit.name || hit.asset) + ' (' + hit.code + ') by ' + attacker(hit.attacker)]),
      ...row.losses.map(loss => [loss.time, 'Lost: ' + (loss.model || loss.asset) + ' (' + loss.code + ') to ' + attacker(loss.attacker) + ', ' + (loss.credits ? compact(loss.credits) : 'value unknown')])].sort((a, b) => b[0] - a[0])
    const [label, tint] = signals[row.signal], dot = el('i', 'dot')
    dot.style.background = tint
    return {top: [el('p', 'kicker', dot, label, row.here ? el('span', 'you', 'You are here') : null), el('h1', '', row.id), el('p', 'text', (units(row.ships, row.stations) || 'No property') + (row.provisional ? ' in the fleet survey.' : ' of yours.'))],
      rest: [events.length ? section('What happened', el('ol', 'beats', ...events.map(([time, text]) => el('li', '', el('time', '', clock(time)), el('span', '', text))))) : null,
        facts([['Hostiles', !row.fresh || personal.stamp == null ? 'Unknown' : patrols || 'None identified in this survey'],
          row.warships && ['Distance', 'Same sector. Distance and targets are unknown.'],
          ['Control', row.owner ? fullName(row.owner) : 'Unknown', row.enemy ? el('span', 'warn', ' · Hostile territory') : ''],
          ['Your ships', row.fresh ? (ships || 'No player ships seen') + ' at ' + clock(row.observed) : row.observed == null ? 'No reading' : 'Outdated, from ' + clock(row.observed)],
          mismatch && ['Counts differ', 'The ownership sweep counted ' + count(row.ships, 'ship') + '. The separate fleet survey classified ' + row.surveyedShips + '. Location and docking status are unknown.'],
          row.destroyed && ['Other losses', 'Civilian ships destroyed by ' + sorted(new Map(Object.entries(row.kills))).map(([id, n]) => name(id) + ' ' + n).join(', ') + (row.lastTradeLoss != null ? ', latest at ' + clock(row.lastTradeLoss) : '')],
          row.lost && ['Your losses', losses(row)]]),
        warnings.length ? section('Trade warnings here', stories(warnings)) : null, links(link('Read its reports', () => pickSector(row.id), 'reports/' + row.id))]}
  }

  function empirePage() {
    const personal = data.stale ? {...data.risk.personal, stale: true} : data.risk.personal
    if (!personal || personal.inventory == null) return {lines: ['Waiting for My Empire data from the companion.']}
    empire = empireSummary(personal)
    const {total, groups} = empire, list = groups.flatMap(([, found]) => found), id = picked('empire', list.map(row => row.id)), open = list.find(row => row.id === id)
    focus = id ?? ''
    const holdings = units(total.ships, total.stations), recent = list.reduce((n, row) => n + row.hits.length, 0)
    const warnings = open ? riskStories(data.riskReports ?? [], '', open.id).map(story) : []
    const line = row => {
      const [label, tint] = signals[row.signal], dot = el('i', 'dot'), told = empireFacts(row)
      dot.style.background = tint
      dot.title = label
      const held = row.provisional ? row.ships ? count(row.ships, 'ship') + ' surveyed' : 'Awaiting counts' : units(row.ships, row.stations) || 'No holdings recorded'
      return {key: row.id, open: row === open, pick: () => pick('empire', row.id, row === open), title: [label, ...told].join(' · '),
        cells: [[dot, el('span', '', row.id), row.here ? el('span', 'you', 'You') : null], held, told[0] ?? muted('Nothing to report'), row.lost ? String(row.lost) : muted('–')], note: told[0]}
    }
    const pack = (title, found) => found.length ? [{group: title}, ...found.map(line)] : []
    return {scope: personal.stale ? 'Feed offline · last known' : personal.surveyed == null ? 'Awaiting fleet survey' : 'Fleet survey ' + clock(personal.surveyed),
      title: recent ? count(recent, 'asset') + ' recently hit' : losses(total),
      lines: [(personal.inventory ? holdings || 'No property recorded' : (holdings ? holdings + ' in fleet survey · ' : '') + 'Awaiting property counts') + (list.length ? ' in ' + count(list.length, 'sector') + '.' : '.'), recent ? losses(total) + '.' : null],
      about: [personal.stamp == null ? 'Standings unavailable until GalNet News reads a save.' : 'Standings from save ' + clock(personal.stamp) + (personal.standingsOld ? '. They may have changed.' : '.'),
        'Sightings cover the whole sector. Distance and targets are unknown. Hits cover the last two minutes.', data.risk.first > data.time - Number(state.hours) * 3600 && 'Loss records begin at ' + clock(data.risk.first) + '.'],
      columns: [{name: 'Sector', width: 'minmax(0,1.3fr)', cls: 'name'}, {name: 'Your property', width: 'minmax(0,.9fr)', cls: 'val'}, {name: 'What is known', width: 'minmax(0,2fr)', cls: 'opt'}, {name: 'Lost', width: '4rem', cls: 'r opt'}],
      rows: [...pack('Needs a look', groups.filter(([key]) => URGENT.includes(key)).flatMap(([, found]) => found)), ...pack('Quiet', groups.filter(([key]) => !URGENT.includes(key)).flatMap(([, found]) => found))],
      none: 'No property or personal incidents recorded yet.', ...(open && empireDetail(open, personal, warnings))}
  }

  const story = item => storyRow(item, {action: () => openAt(plain(item.location), item.id), detail: count(item.facts.ships, 'ship')})
  let data = null, last = null
  function draw(next) {
    data = next
    const {channel, hours, riskSector, riskRank: rank} = state, view = viewed(), personal = view === 'empire', sector = personal ? '' : riskSector
    for (const node of $('riskViews').children) node.setAttribute('aria-pressed', node.dataset.view === view)
    $('riskControls').hidden = personal
    const ready = !!data.risk?.traffic.ready
    $('riskSort').hidden = view !== 'sector' || !ready || !!sector
    $('risk').setAttribute('aria-label', personal ? 'My Empire' : 'Trade risk')
    if (!data.risk) {
      summary = empire = null
      if (changed('risk', [data === demo, personal])) write('risk', {lines: [data === demo ? 'This page needs a live game.' : 'Waiting for trade data…']}, {moved: true})
      return
    }
    if (!changed('risk', [data.run, data.stale, hours, data.risk, data.riskReports, channel, sector, rank, view, state.picks, narrow.matches])) return
    const spot = [view, sector].join('|'), moved = spot !== last
    last = spot
    summary = riskSummary(data.risk, {channel, sector, rank})
    empire = null
    focus = sector
    if (personal) return write('risk', empirePage(), {moved, key: view})
    const {total, sectors, attackers, wares} = summary, start = data.time - Number(hours) * 3600, [[foe, n] = []] = sorted(total.attackers)
    const page = view === 'attacker' ? attackerPage(attackers) : view === 'ware' ? cargoPage(wares, total) : sectorPage(sectors, sector, ready)
    // The warnings follow the open sector or attacker.
    const local = riskStories((data.riskReports ?? []).filter(s => view !== 'attacker' || s.facts.attacker === state.picks.attacker || !state.picks.attacker), channel, view === 'sector' ? focus : sector)
    if (local.length && (page.top || view === 'ware')) page.rest = [...page.rest ?? [], section('Trade warnings', stories(local.map(story)))]
    write('risk', {...page, title: total.count ? count(total.count, 'civilian ship') + ' lost' : 'No civilian ships lost',
      lines: [total.count ? worth(total)[0].toUpperCase() + worth(total).slice(1) + ' of hulls' + (total.cargo ? ' and at least ' + compact(total.cargo) + ' of cargo' : '') + '. ' +
        (n * 2 > total.count ? 'Most fell to ' : 'The main attacker was ') + (foe === 'player' ? 'you' : fullName(foe)) + '.' : null],
      scope: data.risk.first > start ? 'Records start ' + clock(data.risk.first) : null,
      about: [ready && '1× is the average risk for a civilian ship in the galaxy. 10× means that ships there are destroyed ten times as often, measured since ' + clock(data.risk.traffic.since) + '.',
        'Bars show who attacked.', coverage(data.risk.traffic, hours) + '.', channel && 'Ratings cover the civilian ships of all factions.'],
      none: 'No civilian ships lost here in ' + span(hours) + '.'}, {moved, key: view})
  }

  return {
    draw, filter, focus: () => focus,
    // Readings follow the page, so the map always matches the list beside it.
    reading(sector) {
      if (viewed() === 'empire') {
        const row = empire?.rows.find(r => r.id === sector)
        return row ? empireReading(row, empire) : null
      }
      const row = summary?.sectors.find(r => r.id === sector)
      return row ? riskReading(row, summary) : null
    },
    key: () => [focus, viewed() === 'empire' ? empire?.rows
      : summary && [state.riskRank, state.riskSector, summary.sectors.map(r => [r.id, r.count, r.rating, [...r.attackers]])]],
    hint: () => !summary ? 'Waiting for trade data.'
      : viewed() === 'empire' ? 'Circle size shows holdings. Red for recent hits, orange for hostiles, yellow for trade warnings.'
      : !summary.sectors.length ? 'No civilian ships lost in ' + span(state.hours) + '.'
      : 'Larger circles mean ' + (summary.byRisk ? 'more risk per ship' : 'more civilian ships lost') + '. Color shows the main attacker.'
  }
}
