// Code, full name, map color, short name.
export const blocs = {
  terran: ['TER', 'Terran Protectorate', '#cfe3f2', 'Terran'],
  argon: ['ARG', 'Argon Federation', '#3c78e6', 'Argon'],
  antigone: ['ANT', 'Antigone Republic', '#5cc0f5', 'Antigone'],
  teladi: ['TEL', 'Teladi Company', '#d8c53a', 'Teladi'],
  paranid: ['PAR', 'Godrealm of the Paranid', '#a95bd6', 'Paranid'],
  holyorder: ['HOP', 'Holy Order of the Pontifex', '#f0a3dc', 'Holy Order'],
  split: ['ZYA', 'Zyarth Patriarchy', '#e08a33', 'Zyarth'],
  boron: ['BOR', 'Queendom of Boron', '#2fb89f', 'Boron'],
  xenon: ['XEN', 'Xenon', '#d93a40', 'Xenon']
}
// Use the same colors on the map, in articles and in war comparisons.
const accents = {
  scaleplate: '#c29461', loanshark: '#ef7050', hatikvah: '#95c95c', khaak: '#ed55d7',
  ministry: '#b0ac49', freesplit: '#ffb574', fallensplit: '#cd795f', scavenger: '#64d9c5',
  kaori: '#a29dfb', alliance: '#a9cbe9', pioneers: '#88a9cf', yaki: '#ee7294',
  buccaneers: '#bc83ff', player: '#7be495'
}
const others = {
  scaleplate: ['Scale Plate Pact', 'Scale Plate', 'SCA'], loanshark: ['Vigor Syndicate', 'Vigor', 'VIG'],
  hatikvah: ['Hatikvah Free League', 'Hatikvah', 'HAT'], khaak: ["Kha'ak", "Kha'ak", 'KHK'],
  ministry: ['Ministry of Finance', 'Ministry', 'MIN'], freesplit: ['Free Families', 'Free Families', 'FRF'],
  fallensplit: ['Fallen Families', 'Fallen Families', 'FAF'], scavenger: ['Riptide Rakers', 'Riptide', 'RIP'],
  kaori: ['Quettanauts', 'Quettanaut', 'QUE'], alliance: ['Alliance of the Word', 'Alliance', 'ALI'],
  pioneers: ['Segaris Pioneers', 'Pioneer', 'PIO'], yaki: ['Yaki', 'Yaki', 'YAK'],
  buccaneers: ["Duke's Buccaneers", 'Buccaneer', 'BUC'], court: ['Court of Curbs', 'Court', 'CUB'],
  trinity: ['Realm of the Trinity', 'Trinity', 'TRI'], holyorderfanatic: ['Holy Order Faithful', 'Faithful', 'HOF'],
  player: ['You', 'Your'], ownerless: ['Unclaimed', 'Unclaimed']
}
const has = Object.hasOwn
const readable = id => id.replaceAll('_', ' ').replace(/\b\w/g, c => c.toUpperCase())
export const fullName = id => has(blocs, id) ? blocs[id][1] : has(others, id) ? others[id][0] : readable(id)
// The letters X4 puts in front of station names.
export const code = id => has(blocs, id) ? blocs[id][0] : has(others, id) ? others[id][2] ?? '' : ''
export const shortName = id => has(blocs, id) ? blocs[id][3] : has(others, id) ? others[id][1] : readable(id)
export const color = id => has(blocs, id) ? blocs[id][2] : has(accents, id) ? accents[id] : '#8196ad'
export const relations = { W: 'Hostile', E: 'Enemy', A: 'Ally', N: 'Neutral' }
// Game text and hand-written copy disagree about apostrophes.
export const plain = name => (name ?? '').replaceAll('’', "'")

const together = names => names.length < 2 ? names.join('') : names.slice(0, -1).join(', ') + ' and ' + names.at(-1)
const count = (n, unit) => n.toLocaleString('en-US') + ' ' + unit + (n === 1 ? '' : 's')

// Match figures.py: round down in steps of five at the third significant digit.
function rounded(value) {
  if (value < 100) return value
  const step = 5 * 10 ** (String(Math.trunc(value)).length - 3)
  return value - value % step
}
export function compact(value) {
  const amount = rounded(value)
  for (const [scale, suffix] of [[1e12, 'T'], [1e9, 'B'], [1e6, 'M'], [1e3, 'K']]) {
    if (amount >= scale) return Number((amount / scale).toPrecision(3)) + suffix + ' Cr'
  }
  return amount + ' Cr'
}

// One way to write what a side lost, on every page.
export const amount = side => side.credits ? (side.unpriced ? '≥ ' : '') + compact(side.credits)
  : side.unpriced || side.count || side.ships || side.stations ? 'Unpriced' : 'None'

export function kind(item) {
  if (item.tag === 'Losses' && item.facts?.stations) return 'Station lost'
  return {Trade: item.facts ? 'Trade warning' : 'Trade', War: 'War report', Intel: 'Intelligence', Tension: 'Diplomacy', Contest: 'Contested sector',
    // A ship can also be sold or handed over.
    Capture: item.facts?.confirmedCapture ? 'Capture' : 'Ownership transfer'}[item.tag] ?? item.tag
}

// Keep the reader and every report list keyed to the label the player sees.
const storyColors = {
  'Contested sector': '#f6b85f', Losses: '#ff8882', 'War report': '#ff88b8',
  Capture: '#63dfbf', 'Ownership transfer': '#63dfbf', Intelligence: '#70c8ff', 'Trade warning': '#c5a1ff',
  'Station lost': '#ff9d67', Battle: '#f798dc', Defence: '#91adff',
  Diplomacy: '#83dfea', Territory: '#e0a1ff', Construction: '#b3db7d',
  Shipping: '#70d6f0', Trade: '#94dbad', Shortage: '#e7d36b',
  Briefing: '#becbe0', Dispatch: '#a3c6e6', Breaking: '#ff738d', Insurance: '#ddbe98'
}
export function storyColor(item) {
  const label = kind(item)
  return has(storyColors, label) ? storyColors[label] : '#b0becf'
}

// Related reports carry only a headline. Some have a public version in "open".
const openThread = item => item.thread ? {...item, thread: item.thread.filter(e => !['Intel', 'Contest'].includes(e.tag))
  .map(({open, ...e}) => open ? {...e, title: open} : e)} : item

// Leave no trace of intelligence reports. A sector story is retold from public events,
// or taken apart again if those alone do not make a story. A battle told from fleet surveys
// goes back to its report of the losses. Keep the server's ranking.
export function withoutIntel(items) {
  return items.filter(item => item.tag !== 'Intel').map(openThread).flatMap(item => {
    if (item.tag !== 'Contest') {
      const shown = item.dispatches ? {...item, dispatches: withoutIntel(item.dispatches)} : item
      if (!item.facts?.public) return [shown]
      const {timeline = null, ...told} = item.facts.public
      // Never inherit edited text from a private report, even for a headline-only public copy.
      const {original, editor, title, body, ...safe} = shown
      return [{...safe, title: '', body: '', ...told, status: 'original', facts: {...item.facts, timeline, public: null}}]
    }
    const {original, editor, title, body, creditLabel, ...rest} = item
    const {parties, start, tenure, credits, shipLosses, unpriced, timeline = null, ...told} = item.facts.public ?? {}
    const dispatches = withoutIntel(item.dispatches ?? [])
    return item.facts.public ? [{...rest, title: '', body: '', ...told, status: 'original', dispatches,
      facts: {playerOrganization: item.facts.playerOrganization, parties, start, tenure, credits, shipLosses, unpriced, timeline, public: null}}] : dispatches
  })
}
// Every surveyed sector. The strip lists only the factions with a news channel.
export function sectorTally(owners, listed) {
  const all = Object.values(owners ?? {}), free = all.filter(id => id === 'ownerless').length, total = Math.max(all.length, listed)
  const others = total - listed - free
  return {total, text: total > listed ? total + ' sectors: ' + listed + ' held by the factions listed here, ' + others + ' by others, ' + free + ' unclaimed'
    : 'All channels, ' + total + ' sectors'}
}
export function lasting(seconds) {
  const minutes = Math.round(seconds / 60), hours = Math.floor(minutes / 60)
  return [hours ? hours + ' h' : '', minutes % 60 || !hours ? minutes % 60 + ' min' : ''].filter(Boolean).join(' ')
}
// The period a story's figures cover. Pages with a fixed range can show other totals for the same fight.
export function coverage(item) {
  const {start, ongoing} = item.facts ?? {}
  if (!['Losses', 'Battle', 'War', 'Contest', 'Trade'].includes(item.tag) || !(item.time - start >= 60)) return ''
  return (ongoing ? 'Since ' + clock(start) + ' · latest ' + clock(item.time) : clock(start) + ' to ' + clock(item.time)) + ' · ' + lasting(item.time - start)
}
export function sectorsOf(item) {
  return [...new Set([item.location, ...(Array.isArray(item.facts?.sectors) ? item.facts.sectors : [])]
    .filter(Boolean).map(plain))]
}
// A profile can name a sector added by a mod, even when it has no coordinates in the bundled map.
export function nearbyReports(news, name, byName) {
  const origin = byName?.get(name)
  if (!origin) return null
  const [x, y] = origin
  const distance = item => Math.min(...sectorsOf(item).filter(n => byName.has(n)).map(n => {
    const spot = byName.get(n)
    return Math.hypot(spot[0] - x, spot[1] - y)
  }))
  return news.filter(item => distance(item) < Infinity).sort((a, b) => distance(a) - distance(b)).slice(0, 5)
}
export function involved(item) {
  const facts = item.facts ?? {}
  const ids = item.tag === 'Losses' || item.tag === 'Trade' && item.facts ? [facts.attacker, ...Object.keys(facts.byOwner ?? {})]
    : item.tag === 'Battle' ? facts.factions ?? item.channels
    : item.tag === 'Contest' ? facts.parties ?? item.channels
    : item.tag === 'Shortage' ? facts.operators ?? item.channels
    : item.tag === 'Briefing' ? [] : item.channels
  return [...new Set(ids.filter(Boolean))].slice(0, 4)
}
export function worth(item) {
  const facts = item.facts ?? {}
  if (item.tag === 'Contest' && facts.unpriced) return amount(facts)
  if (['Losses', 'Trade', 'War', 'Capture', 'Contest'].includes(item.tag)) return facts.credits ? item.creditLabel ?? compact(facts.credits) : ''
  if (item.tag === 'Battle') return facts.destroyedCredits ? compact(facts.destroyedCredits) : facts.ships === 0 ? 'No losses' : ''
  if (item.tag === 'Shortage') return facts.recovered ? 'Cleared' : facts.credits ? item.creditLabel ?? compact(facts.credits) : ''
  return ''
}

// Losses are confirmed hulls. Survey counts describe who was present at a given instant.
export function campaignStats(item) {
  if (item.tag !== 'Contest') return null
  const facts = item.facts ?? {}
  const name = id => id === 'player' ? facts.playerOrganization || 'Independent' : shortName(id)
  const sides = Object.entries(facts.shipLosses ?? {}).map(([id, side]) => ({
    id, name: name(id), ships: side.ships, military: side.military, civil: side.civil,
    unknown: side.ships - side.military - side.civil, value: amount(side), credits: side.credits,
    models: Object.entries(side.models).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .map(([model, n]) => model + (n > 1 ? ' × ' + n : '')).join(' · ')
  })).sort((a, b) => b.ships - a.ships || b.credits - a.credits)
  const assaults = (facts.assaults ?? []).map(a => {
    const outcome = a.outcome === 'retreat' ? 'Withdrew' + (a.reason === 'expired' ? ' before establishing a station' : '')
      : a.outcome === 'end' ? (a.reason === 'claimed' ? 'Established a foothold' : 'Operation ended') : 'Attack ordered'
    const surveys = [['Before the order', a.before], ['Most ' + name(a.attacker) + ' warships observed', a.peak], ['Latest during attack', a.during]]
      .filter(([, point]) => point).map(([label, point]) => {
        const counts = Object.entries(point.counts).map(([f, n]) => name(f) + ' ' + n)
        return {time: clock(point.time), label, counts: counts.join(' · ')}
      })
    return {faction: name(a.attacker), period: clock(a.start) + (a.end == null ? '' : '–' + clock(a.end)),
      text: outcome + (a.lost == null ? '' : a.lost ? ' · ' + count(a.lost, 'ship') + ' lost' : ' · No recorded ship losses'), surveys}
  })
  if (!sides.length && !assaults.length) return null
  const total = sides.reduce((n, s) => n + s.ships, 0)
  return {sides, assaults, total: count(total, 'ship') + ' lost', value: amount(facts), peak: sides[0]?.ships,
    unknown: sides.some(s => s.unknown > 0)}
}

const UNITS = 160
// Nobody counts more marks than this. A large battle gets one bar for each side instead.
const MARKS = 40
// One mark per ship, station or sector. A null id is an outline, 'mixed' has no known owner.
export function figure(item) {
  const facts = item.facts ?? {}
  const label = id => id === 'player' ? facts.playerOrganization || 'Independent' : shortName(id)
  if (item.tag === 'Shortage' && Number.isInteger(facts.target)) {
    const rows = [['stock', facts.current, 'In stock'], ['incoming', facts.incoming, 'On the way'],
      ['missing', facts.recovered ? 0 : facts.uncovered, 'Still missing']].filter(([, n]) => Number.isInteger(n))
    return {bar: rows.filter(([, n]) => n > 0).map(([id, n]) => ({id, n})),
      legend: rows.map(([id, n, text]) => ({id, text, value: rounded(n).toLocaleString('en-US'), title: n.toLocaleString('en-US')}))}
  }
  if (item.tag === 'Territory') {
    const held = facts.to, id = facts.previous ?? item.channels[0]
    if (!Number.isInteger(held) || held > UNITS) return null
    const lost = Math.max(0, (facts.from ?? held) - held)
    return {units: [{id, n: held}, {id: null, n: lost}].filter(u => u.n),
      legend: [{id, text: count(held, 'sector') + ' held by ' + label(id), value: ''},
        ...(lost ? [{id: null, text: lost + ' lost', value: ''}] : [])]}
  }
  // Who held a contested sector, and for how long. An outline is an unclaimed spell.
  if (item.tag === 'Contest') {
    const spells = facts.tenure ?? []
    if (spells.length < 2) return null
    const free = id => id === 'ownerless'
    return {bar: spells.map(([id, start, end]) => ({id: free(id) ? null : id, n: Math.max(1, Math.round(end - start)), outline: free(id)})),
      legend: spells.map(([id, start, end], i) => ({id: free(id) ? null : id, outline: free(id),
        text: free(id) ? 'Unclaimed' : 'Held by ' + label(id),
        value: i === spells.length - 1 ? 'since ' + clock(start) : clock(start) + '–' + clock(end)}))}
  }
  if (item.tag === 'War' && facts.sides) {
    const rows = Object.entries(facts.sides)
    if (rows.length !== 2) return null
    return figure({tag: 'Losses', facts: {playerOrganization: facts.playerOrganization, ships: rows[0][1].ships + rows[1][1].ships, stations: rows[0][1].stations + rows[1][1].stations,
      lossesByOwner: Object.fromEntries(rows), byOwner: Object.fromEntries(rows.map(([id, side]) => [id, side.credits]))}})
  }
  if (!['Losses', 'Battle', 'Trade'].includes(item.tag) || !item.facts) return null
  const lost = (facts.ships ?? 0) + (facts.stations ?? 0)
  const owners = Object.keys(facts.byOwner ?? {})
  const tally = facts.lossesByOwner ??
    (owners.length === 1 ? {[owners[0]]: {ships: facts.ships ?? 0, stations: facts.stations ?? 0}} : null)
  const units = [], legend = []
  const price = id => facts.byOwner?.[id] ? {value: compact(facts.byOwner[id]),
    title: facts.byOwner[id].toLocaleString('en-US') + ' Cr'} : {value: ''}
  if (tally) {
    const rows = Object.entries(tally).sort((a, b) => b[1].ships + b[1].stations - a[1].ships - a[1].stations)
    for (const [id, {ships, stations}] of rows) {
      if (!ships && !stations) continue
      units.push({id, n: ships + stations})
      const name = label(id)
      const text = !stations ? count(ships, name + ' ship') : !ships ? count(stations, name + ' station')
        : count(ships, name + ' ship') + ' and ' + count(stations, 'station')
      legend.push({id, text: text + ' destroyed', ...price(id)})
    }
  } else if (lost) {
    units.push({id: 'mixed', n: lost})
    legend.push({id: 'mixed', text: count(lost, facts.stations ? 'asset' : 'ship') + ' destroyed', value: ''})
    for (const id of owners.sort((a, b) => facts.byOwner[b] - facts.byOwner[a])) {
      legend.push({id, text: label(id) + ' losses', ...price(id)})
    }
  }
  // The bridge can see a destruction without first observing a hit. New reports
  // exclude actual destroyed IDs from the outlines, independent of loss totals.
  const rest = facts.periodStart === facts.start ? (facts.targets ?? 0) - lost : 0
  if (facts.underFireByOwner) {
    for (const [id, n] of Object.entries(facts.underFireByOwner).sort((a, b) => b[1] - a[1])) {
      if (!n) continue
      units.push({id, n, outline: true})
      const interval = facts.periodStart > facts.start ? ' this period' : ''
      legend.push({id, outline: true, text: count(n, label(id) + ' target') + ' under fire' + interval, value: ''})
    }
  } else if (rest > 0) {
    units.push({id: null, n: rest})
    legend.push({id: null, text: count(rest, 'target') + ' under fire · owner unrecorded', value: ''})
  }
  if (!units.length) return null
  if (units.reduce((sum, u) => sum + u.n, 0) <= MARKS) return {units, legend}
  if (!tally) return {bar: units, legend}
  const sides = [...new Set(units.map(u => u.id))].map(id => {
    const {ships = 0, stations = 0} = tally[id] ?? {}
    const hit = units.filter(u => u.id === id && u.outline || id === null && u.id === null).reduce((n, u) => n + u.n, 0)
    return {id, name: id === null ? 'Owner unrecorded' : label(id), lost: ships + stations, hit, ...price(id),
      text: [toll({ships, stations}) + ' destroyed', hit && hit.toLocaleString('en-US') + (ships + stations ? ' more' : '') + ' under fire'].filter(Boolean)
        .slice(ships + stations ? 0 : 1).join(' · ')}
  })
  return {sides, peak: Math.max(...sides.map(s => s.lost + s.hit))}
}

// Ships counted on each side of a battle, for a row of marks. Small bystanders are left to a total.
export function forces(item) {
  const {forces: found, lossesByOwner: lost = {}, playerOrganization} = item.facts ?? {}
  const all = Object.entries(found ?? {}).map(([id, side]) => ({id, ...side}))
  if (!all.length || all.some(s => !(s.seen >= s.lost)) || Object.values(lost).some(s => s.stations)) return null
  const most = Math.max(...all.map(s => s.seen)), rank = (a, b) => b.lost - a.lost || b.seen - a.seen
  const sides = all.filter(s => s.seen >= Math.max(3, most / 12)).sort(rank).slice(0, 3)
  if (most < 5 || most > 400) return null
  const total = Object.values(lost).reduce((n, s) => n + s.ships, 0), others = total - sides.reduce((n, s) => n + s.lost, 0)
  return {sides: sides.map(s => ({...s, name: s.id === 'player' ? playerOrganization || 'Independent' : shortName(s.id)})), others: Math.max(0, others)}
}

/* ---------- Losses ---------- */

const lossTotal = () => ({ships: 0, stations: 0, count: 0, credits: 0, unpriced: 0})
function addLoss(total, group) {
  total[group.hull === 'station' ? 'stations' : 'ships'] += group.count
  for (const key of ['count', 'credits', 'unpriced']) total[key] += group[key]
}
function bucket(table, id) {
  if (!table.has(id)) table.set(id, {...lossTotal(), id})
  return table.get(id)
}

// The map retains all sectors while the panel drills down into one of them.
// The ledger counts each destruction once, even when several reports mention it.
export function lossSummary(groups, {channel, lossSector, metric, split, exchange}) {
  const owners = new Map(), places = new Map(), destroyed = new Map(), total = lossTotal()
  const roles = {military: 0, civilian: 0, unknown: 0}
  const fighting = new Map()
  let largest = null
  for (const group of groups) {
    const sector = plain(group.sector)
    const local = !lossSector || sector === lossSector
    const {owner, attacker} = group
    const confirmed = attacker && attacker !== owner && !['unknown', 'ownerless'].includes(attacker)
    if (local && confirmed) {
      addLoss(bucket(destroyed, attacker), group)
    }
    if (channel && channel !== owner) continue
    const place = bucket(places, sector)
    place.by ??= new Map()
    addLoss(place, group)
    addLoss(bucket(place.by, owner), group)
    if (!local) continue
    addLoss(total, group)
    if (confirmed && sector && sector !== 'Unknown Sector') addLoss(bucket(fighting, sector), group)
    if (group.hull !== 'station') {
      roles.military += group.military ?? 0
      roles.civilian += group.civilian ?? 0
      roles.unknown += group.count - (group.civilian ?? 0) - (group.military ?? 0)
      if (group.largest?.credits > (largest?.credits ?? 0)) {
        largest = {...group.largest, sector, owner, hull: group.hull}
      }
    }
    const row = bucket(owners, owner)
    addLoss(row, group)
    row.parts ??= new Map()
    const part = split === 'sector' ? sector : split === 'attacker' && attacker === 'ownerless' ? 'unknown' : group[split]
    addLoss(bucket(row.parts, part), group)
  }
  const rank = (a, b) => b[metric] - a[metric] || b.count - a.count || b.credits - a.credits || a.id.localeCompare(b.id)
  if (exchange) for (const id of destroyed.keys()) {
    if (!channel || channel === id) bucket(owners, id)
  }
  const rows = [...owners.values()].sort(rank).map(row => ({
    ...row, parts: row.parts ? [...row.parts.values()].sort(rank) : [], destroyed: destroyed.get(row.id) ?? lossTotal()
  }))
  if (exchange) rows.sort((a, b) => b[metric] + b.destroyed[metric] - a[metric] - a.destroyed[metric] || rank(a, b))
  const map = Object.fromEntries([...places].map(([name, {by, ...place}]) =>
    [name, {...place, leader: [...by.values()].sort(rank)[0].id}]))
  const peak = exchange ? Math.max(1, ...rows.flatMap(r => [r[metric], r.destroyed[metric]])) : Math.max(1, rows[0]?.[metric] ?? 0)
  const contested = [...fighting.values()].sort((a, b) => b.count - a.count || b.credits - a.credits || a.id.localeCompare(b.id))[0]
  return {rows, total, map, peak, roles, largest, contested}
}

// Preserve exact proportions and the full breakdown when a row is expanded.
export function lossSegments(parts, metric) {
  const visible = parts.filter(p => p[metric] > 0)
  if (visible.length <= 3) return visible
  const other = {...lossTotal(), other: visible.length - 3}
  for (const part of visible.slice(3)) {
    for (const key of Object.keys(lossTotal())) other[key] += part[key]
  }
  return [...visible.slice(0, 3), other]
}

export function lossStories(reports, channel, sector) {
  return reports.flatMap(item => {
    let f = item.facts
    if (sector) {
      // A war spans sectors, while a linked battle only prices its own location.
      if (item.tag === 'War') {
        f = Object.entries(f.breakdown ?? {}).find(([place]) => plain(place) === sector)?.[1]
        if (!f) return []
      } else if (plain(item.location) !== sector) return []
    }
    // Battle credits measure exposure. Only destroyed hulls belong in this ranking.
    const credits = channel ? f.sides?.[channel]?.credits ?? f.byOwner?.[channel]
      : item.tag === 'Battle' ? f.destroyedCredits : f.credits
    const unpriced = f.sides ? Object.entries(f.sides).some(([id, side]) =>
      (!channel || channel === id) && side.unpriced) : f.unpriced
    return credits > 0 ? [{...item, credits, unpriced}] : []
  }).sort((a, b) => b.credits - a.credits || b.time - a.time).slice(0, 5)
}

/* ---------- War footing ---------- */

export const span = hours => 'the last ' + (Number(hours) === 1 ? 'hour' : hours + ' hours')
const LEAD = 1.5
// Fronts seen from one faction. Without one, each front reads from the side that lost more.
export function footing(war, id = null) {
  const rows = (Array.isArray(war?.fronts) ? war.fronts : []).filter(front => !id || has(front.sides, id)).map(front => {
    const [a, b] = Object.entries(front.sides).sort((x, y) => id ? (y[0] === id) - (x[0] === id) : y[1].credits - x[1].credits)
    return {us: a[0], them: b[0], lost: a[1], won: b[1], sectors: front.sectors ?? []}
  })
  const sum = key => ['ships', 'stations', 'credits', 'unpriced'].reduce((all, k) => ({...all, [k]: rows.reduce((n, r) => n + (r[key][k] ?? 0), 0)}), {})
  return {rows, lost: sum('lost'), won: sum('won'), since: war?.since,
    peak: Math.max(1, ...rows.flatMap(r => [r.lost.credits, r.won.credits]))}
}
export function footingSummary({rows, lost, won, since}, hours, now) {
  const period = Number.isFinite(since) && since > now - hours * 3600
    ? 'since the first recorded loss at ' + clock(since) : 'in ' + span(hours)
  if (!rows.length) return 'No confirmed losses against another faction ' + period + '.'
  const worth = side => toll(side) + (side.credits ? ' worth ' + (side.unpriced ? 'at least ' : '') + compact(side.credits).replace(' ', '\u00a0') : '')
  const unpriced = (!lost.credits && !won.credits) || [lost, won].some(s => s.unpriced || (!s.credits && (s.ships || s.stations)))
  // Losses show the cost of a war, not who is winning it. The Wars page weighs the rest.
  const verdict = unpriced ? 'Incomplete valuations' : lost.credits >= won.credits * LEAD ? 'Lost more than it destroyed'
    : won.credits >= lost.credits * LEAD ? 'Destroyed more than it lost' : 'About even losses'
  return verdict + ' ' + period + '. Lost ' + worth(lost) + ' and destroyed ' + worth(won) + '.'
}
export const toll = side => [side.ships && count(side.ships, 'ship'), side.stations && count(side.stations, 'station')]
  .filter(Boolean).join(' and ') || 'none'
// The factions in a story that have a war on record, with the beaten side first.
export function belligerents(item, war) {
  const facts = item?.facts ?? {}
  if (!['Losses', 'Battle', 'War', 'Trade', 'Intel', 'Territory', 'Capture', 'Contest'].includes(item?.tag)) return []
  const ids = [facts.outcome?.loser, facts.outcome?.winner, facts.loser, facts.winner, facts.attacker,
    ...Object.keys(facts.sides ?? {}), ...Object.keys(facts.byOwner ?? {}), ...(facts.factions ?? []), ...(facts.parties ?? []), facts.victim, ...(item.channels ?? [])]
  return [...new Set(ids.filter(Boolean))].filter(id => footing(war, id).rows.length).slice(0, 4)
}

// X4 relations are directional. A shared cell shows the worse of the two.
export function stance(rows, a, b) {
  const views = [rows.find(r => r.id === a)?.relations[b], rows.find(r => r.id === b)?.relations[a]]
  return [...'WENA'].find(state => views.includes(state)) ?? 'N'
}
export function relationSummary(rows, selected) {
  const ids = rows.map(r => r.id)
  return Object.keys(relations).map(state => {
    if (selected) {
      const own = rows.find(r => r.id === selected).relations
      return {state, text: ids.filter(id => id !== selected && own[id] === state).map(shortName).join(', ') || 'None'}
    }
    let pairs = ids.flatMap((a, i) => ids.slice(i + 1).filter(b => stance(rows, a, b) === state).map(b => [a, b]))
    if (state === 'N') return {state, text: pairs.length ? count(pairs.length, 'pair') : 'None'}
    const parts = []
    for (const id of ids) {
      if (ids.length > 2 && ids.every(b => b === id || stance(rows, id, b) === state)) {
        parts.push(shortName(id) + ' with everyone')
        pairs = pairs.filter(p => !p.includes(id))
      }
    }
    if (pairs.length > 3) parts.push(pairs.length + (parts.length ? ' other pairs' : ' pairs'))
    else while (pairs.length) {
      const id = ids.reduce((best, x) => pairs.filter(p => p.includes(x)).length > pairs.filter(p => p.includes(best)).length ? x : best)
      parts.push(shortName(id) + ' with ' + together(pairs.filter(p => p.includes(id)).map(p => shortName(p[0] === id ? p[1] : p[0]))))
      pairs = pairs.filter(p => !p.includes(id))
    }
    return {state, text: parts.join(', ') || 'None'}
  })
}

export function articleNote(item) {
  if (!item.facts?.credits) return item.reward ?? ''
  const total = item.creditLabel ?? (item.tag === 'Battle' ? compact(item.facts.credits) : item.facts.credits.toLocaleString('en-US') + ' Cr')
  if (['Losses', 'Trade', 'War', 'Contest'].includes(item.tag)) return 'Estimated losses · ' + (item.facts.unpriced ? 'at least ' : '') + total
  if (item.tag === 'Battle') return 'Estimated losses · ' + compact(item.facts.destroyedCredits ?? 0) + ' · Targets hit were worth ' + total
  if (item.tag === 'Capture') return 'Estimated value · ' + total
  if (item.tag !== 'Shortage') return item.reward ?? ''
  return total + ' · ' + (Number.isInteger(item.facts.incoming)
    ? 'Estimate at average prices after deducting reserved incoming deliveries.'
    : 'Stock gap at average prices, before incoming deliveries.')
}
export function exactFigures(item) {
  const facts = item.facts
  if (!facts?.credits) return ''
  const detail = [facts.credits.toLocaleString('en-US') + ' Cr']
  if (item.tag === 'Shortage') {
    for (const [key, label] of [['target', 'Target'], ['current', 'In stock'],
                                ['incoming', 'Incoming'], ['uncovered', 'Uncovered']]) {
      if (Number.isInteger(facts[key])) detail.push(label + ' ' + facts[key].toLocaleString('en-US'))
    }
  }
  return detail.join(' · ')
}
export function clock(seconds) {
  const pad = n => String(Math.floor(n)).padStart(2, '0')
  return pad(seconds / 3600) + ':' + pad(seconds / 60 % 60)
}
const ids = Object.keys(blocs)
const matrix = ['-EENNEENW','E-ANNEEAW','EA-NNEEAW','NNN-NNNNW','NNNN-ENNW',
                'EEENE-NEW','EEENNN-WW','NAANNEW-W','WWWWWWWW-']
export const demo = {
  session: 'demo', time: 9540, ship: 'Theseus Vanguard', sector: "Heretic’s End",
  factions: ids.map((id, i) => ({
    id, sectors: [8, 12, 5, 11, 11, 6, 8, 9, 19][i],
    relations: Object.fromEntries(ids.map((other, j) => [other, matrix[i][j]]))
  })),
  news: [
    ['Dispatch', 'Sanctum Verge', 'Unverified firefight stalls convoys in Sanctum Verge',
      'Jump-gate transponders recorded five ships exchanging fire near the lane marker. Civilian haulers are rerouting until the sector patrol gives the all-clear.', ['terran', 'antigone']],
    ['Breaking', 'Second Contact II Flashpoint', 'Defense alert as capitals clash in Second Contact',
      'Relay beacons in Antigone Republic territory logged three vessels trading fire, including a hostile capital ship. Trade insurers have raised transit premiums.', ['antigone', 'argon', 'holyorder']],
    ['Breaking', 'Matrix #451', 'Capital contacts trade fire near the Matrix gate',
      'Long-range sensors picked up a Xenon destroyer moving toward the acceleration gate. Split patrol craft have diverted civilian traffic.', ['xenon', 'split']],
    ['Insurance', 'Tharka’s Cascade XV', 'Independent convoy holding the line',
      'Automated distress beacons report a cluster of damaged hulls. A Teladi salvage crew is waiting for a safe route through the debris field.', ['teladi', 'xenon']],
    ['Trade', 'Great Reef', 'Boron shipyards invite new supply contracts',
      'Wharf managers are seeking reliable shipments of hull parts and advanced electronics. Priority docking is available to registered suppliers.', ['boron', 'argon']],
    ['Dispatch', 'Pontifex’s Claim', 'Border patrols return to the southern gate',
      'Paranid observers report that patrols resumed after a brief interruption to freight traffic.', ['paranid', 'holyorder']]
  ].map(([tag, location, title, body, channels], i) => ({id: 'demo/' + i, tag, location, title, body, channels, time: 9480 - 60 * i})),
  offers: 3,
  missions: [
    ['Active plot', 'Hyperion Sightings', 'A mysterious broadcaster is reporting sightings of a vessel known as the Hyperion. Follow the signal and investigate the last confirmed sighting.', 'Trail the Hyperion'],
    ['Plot offer', 'Join Hatikvah’s Trade Revolution', 'The Hatikvah Free League invites new friends and allies to help shape the future of independent trade.', 'Hatikvah'],
    ['Plot offer', 'The Alliance Invitation', 'Scientists at the Alliance have detected unusual readings. Meet their representative to discuss the investigation.', 'Alliance of the Word'],
    ['Deliver', 'Looking for new couriers', 'Looking for a pilot to deliver a sealed package. A fast ship and a discreet approach are essential.', '45,988 Cr']
  ].map(([tag, title, body, reward]) => ({tag, title, body, reward}))
}

// No timings on older bridges, or when game data needs the entire mapping.
export function performanceNote(p, collection) {
  if (collection?.available === false) return 'Analytics channel unavailable. Check the GalNet News log.'
  if (!p?.count || !p.stages || !p.session) return ''
  const ms = n => Number(n).toFixed(3) + ' ms'
  const lines = [
    'Native bridge · last ' + p.windowSeconds + ' s · ' + p.count.toLocaleString('en-US') + ' UI frames',
    'Mean ' + ms(p.meanMs) + ' · p99 ≤ ' + ms(p.p99UpperMs) + ' · peak ' + ms(p.maxMs),
    'Frames above 0.5 ms · ' + p.overHalfMs + '   Above 1 ms · ' + p.overOneMs,
    '', 'Time per call · mean / peak'
  ]
  for (const [key, label] of [['snapshot', 'Snapshot'], ['diplomacy', 'Diplomacy'], ['incidents', 'Incidents'],
    ['survey', 'Survey'], ['outlook', 'Plans and relations'], ['census', 'Fleet census'],
    ['launch', 'Ship launches'], ['map', 'Map'], ['idle', 'Idle checks']]) {
    const stage = p.stages[key]
    if (stage?.count) lines.push(label + ' (' + stage.count + ') · ' + ms(stage.meanMs) + ' / ' + ms(stage.maxMs))
  }
  lines.push('', 'Since load · peak ' + ms(p.session.maxMs) + ' · ' + p.session.overOneMs + ' frames above 1 ms')
  if (collection?.available) {
    lines.push(collection.fleetTime == null ? 'Waiting for a complete fleet survey' :
      'Fleet survey · ' + collection.fleetShips.toLocaleString('en-US') + ' ships in ' + collection.fleetSectors + ' sectors')
    lines.push('Launches · ' + (collection.launches ?? 0))
    if (collection.missed || collection.invalid) lines.push('Analytics gaps · ' + (collection.missed ?? 0) +
      '   Invalid records · ' + (collection.invalid ?? 0))
  }
  return lines.join('\n')
}

export function validFrame(d) {
  return d?.schema === 1 && typeof d.session === 'string' && Number.isFinite(d.time) &&
    typeof d.ship === 'string' && typeof d.sector === 'string' && Number.isInteger(d.offers) &&
    Array.isArray(d.factions) && d.factions.length > 0 && d.factions.length <= ids.length &&
    new Set(d.factions.map(row => row?.id)).size === d.factions.length &&
    d.factions.every(row => ids.includes(row?.id) && Number.isInteger(row.sectors) && row.sectors >= 0 &&
      d.factions.every(other => row === other || Object.hasOwn(relations, row.relations?.[other.id]))) &&
    (d.mission === null || ['title','body','reward','id'].every(key => typeof d.mission?.[key] === 'string'))
}

// Live articles are shared by all readers and already ordered by the server.
export function edition(frame) {
  const sound = list => (Array.isArray(list) ? list : []).filter(item => Array.isArray(item?.channels) &&
    typeof item.title === 'string' && typeof item.body === 'string' && Number.isFinite(item.time))
  const news = sound(frame.news)
  const missions = frame.mission ? [{...frame.mission, tag: 'Active mission'}] : []
  missions.push({tag: 'Blackboard', title: frame.offers + (frame.offers === 1 ? ' available offer' : ' available offers'),
    body: 'Open the X4 mission offers menu to review contracts and accept a mission.'})
  return {...frame, news, missions, wire: sound(frame.wire)}
}
