// The Invasions panel: what each faction is attacking, what it still lacks and what that means for you.
import {clock, color, compact, demo, footing, fullName, plain, shortName, span, toll} from './feed.mjs'

const VIEWS = {operations: 'Operations', fronts: 'Fronts', forces: 'Forces', record: 'Record'}
const count = (n, one, many = one + 's') => n.toLocaleString('en-US') + ' ' + (n === 1 ? one : many)
const sum = values => values.reduce((a, b) => a + b, 0)
const fleet = (field, id) => Object.values(field?.ships[id] ?? {}).reduce((a, b) => a + b, 0)
const free = id => !id || id === 'ownerless' || id === 'unknown'
const holderName = id => free(id) ? id ? 'Unclaimed' : 'Unknown holder' : id === 'player' ? 'You' : shortName(id)
const round = n => n == null ? 'Unknown' : Math.round(n).toLocaleString('en-US')
const SIZES = {xl: 'XL', l: 'L', m: 'M', s: 'S'}
export const OUTCOMES = {active: 'Under way', captured: 'Took the sector', foothold: 'Gained a foothold', withdrew: 'Withdrew',
  cancelled: 'Called off', unknown: 'Ended, outcome unknown'}
const WON = ['captured', 'foothold']

// The strength threshold alone cannot establish that all launch conditions are met.
export function readiness({force}) {
  if (!force?.minimum || force.ready == null) return null
  const inPlace = force.ready / force.minimum
  const assigned = force.strength == null ? null : Math.max(inPlace, force.strength / force.minimum)
  return {inPlace, assigned, stage: inPlace >= 1 ? 'ready' : inPlace > 0 || assigned >= 1 ? 'gathering' : 'early'}
}

export function comparison(op) {
  const defenders = [...new Set([op.holder, ...op.guard.map(g => g.faction)])].filter(id => !free(id) && id !== op.faction)
  const local = op.field && (op.phase !== 'attacking' || op.field.priority || op.field.time >= op.since)
  return {
    defenders,
    attack: op.force?.strength ?? null,
    defence: !op.force || op.guard.some(g => g.strength == null) ? null : sum(op.guard.map(g => g.strength)),
    ours: local ? fleet(op.field, op.faction) : null,
    theirs: local && defenders.length ? sum(defenders.map(id => fleet(op.field, id))) : null
  }
}

export function stage(op, now) {
  if (op.phase === 'retreating') return 'Withdrawing'
  if (op.phase === 'preparing') {
    const r = readiness(op)
    if (!r) return 'Awaiting force survey'
    if (r.stage !== 'ready') return 'Gathering forces'
    return op.earliest && now >= op.earliest ? 'Awaiting launch conditions' : 'Strength met'
  }
  if (op.holder === op.faction) return 'Sector claimed'
  if (op.lastFight != null && now - op.lastFight <= 120) return 'Fighting in sector'
  if (op.builder?.last && op.field?.builders?.[op.faction]) return 'Builder present'
  return comparison(op).ours ? 'Warships in sector' : 'Assault launched'
}

export function obstacle(op, now = 0) {
  const {force, field, builder} = op
  if (op.phase === 'retreating') return 'Withdrawal ordered. No claiming station was confirmed in time.'
  if (op.phase === 'preparing') {
    const r = readiness(op)
    if (!r) return 'Launch strength is unknown.'
    if (r.stage === 'ready') return op.earliest && now < op.earliest
      ? 'The strength target is met. Minimum preparation runs until about ' + clock(op.earliest) + '.'
      : 'The strength target is met. Staging, construction or other orders may still delay launch.'
    if (r.assigned == null) return 'Total assigned strength is unknown.'
    if (r.assigned >= 1) return 'Assigned strength meets the target. ' + Math.floor(100 * r.inPlace) + '% is in position.'
    return r.assigned ? 'Assigned strength is ' + Math.floor(100 * r.assigned) + '% of the target.' : 'No strength assigned yet.'
  }
  if (op.holder === op.faction) return 'The attacking faction now controls this sector.'
  if (!field || !builder?.surveys) return builder?.surveys
    ? 'The last local ship count is out of date. Waiting for an update.'
    : 'Invasion underway. Waiting for updated local ship counts.'
  if (field.builders?.[op.faction]) return 'A construction ship is present. Its assignment is unknown.'
  const progress = comparison(op).ours ? 'The attacker needs a station that can claim the sector.' : 'No attacking warships seen in the latest survey.'
  return progress + (builder.last ? ' A builder was last seen at ' + clock(builder.last) + '.' : ' No builder sighted yet.')
}

export function remaining(op, now) {
  if (op.deadline == null) return op.phase === 'attacking' ? 'Time left unknown' : ''
  const left = Math.ceil((op.deadline - now) / 60)
  return left > 0 ? left + ' min left' : 'Deadline passed'
}

export function stake(op) {
  if (!op.stake) return ''
  const {ships, stations, mode} = op.stake, name = shortName(op.faction)
  return 'You have ' + [ships && count(ships, 'ship'), stations && count(stations, 'station')].filter(Boolean).join(' and ') + ' here. ' +
    ({all: name + ' attacks you on sight.', warships: name + ' attacks your warships on sight.'}[mode]
      ?? (mode ? name + ' does not attack you on sight.' : 'Your standing with ' + name + ' is not known.'))
}

const involves = (op, id) => !id || op.faction === id || op.holder === id || op.guard?.some(g => g.faction === id)
export function invasionSummary(report, {channel = '', sector = ''} = {}) {
  const operations = report.operations.map(o => ({...o, sector: plain(o.sector)}))
  const all = operations.filter(o => involves(o, channel) && (!sector || o.sector === sector))
  const near = o => { const r = readiness(o); return r ? [Math.min(1, r.inPlace), Math.min(1, r.assigned), r.inPlace] : [-1, -1, -1] }
  const preparing = all.filter(o => o.phase === 'preparing').map(o => [o, near(o)])
    .sort(([a, x], [b, y]) => y[0] - x[0] || y[1] - x[1] || y[2] - x[2] || !!b.stake - !!a.stake || a.sector.localeCompare(b.sector)).map(([o]) => o)
  const stage = o => readiness(o)?.stage ?? 'unknown'
  const at = phase => all.filter(o => o.phase === phase).sort((a, b) => b.since - a.since)
  return {all, attacking: at('attacking'), retreating: at('retreating'),
    ready: preparing.filter(o => stage(o) === 'ready'), gathering: preparing.filter(o => stage(o) === 'gathering'),
    early: preparing.filter(o => stage(o) === 'early'), unknown: preparing.filter(o => stage(o) === 'unknown'),
    attacks: report.attacks.map(a => ({...a, sector: plain(a.sector)}))
      .filter(a => (!channel || a.faction === channel || a.holder === channel || a.defenders?.includes(channel)) && (!sector || a.sector === sector)).reverse()}
}

// Rivals that aim invasions at each other's sectors. Unclaimed sectors have no rival, so they stand alone.
export function fronts(operations) {
  const pairs = new Map()
  for (const op of operations) {
    const held = !free(op.holder) && op.holder !== op.faction
    const ids = held ? [op.faction, op.holder].sort() : [op.faction, null]
    const key = ids.join('/')
    const pair = pairs.get(key) ?? pairs.set(key, {key, ids, plans: [], strength: {}, live: 0, near: 0}).get(key)
    pair.plans.push(op)
    pair.strength[op.faction] = op.force?.strength == null || pair.strength[op.faction] === null
      ? null : (pair.strength[op.faction] ?? 0) + op.force.strength
    pair.live += op.phase === 'attacking'
    pair.near += op.phase === 'preparing' && ['gathering', 'ready'].includes(readiness(op)?.stage)
  }
  return [...pairs.values()].map(p => ({...p, mutual: !!p.ids[1] && new Set(p.plans.map(o => o.faction)).size > 1}))
    .sort((a, b) => b.live - a.live || b.near - a.near || sum(Object.values(b.strength)) - sum(Object.values(a.strength)) || a.key.localeCompare(b.key))
}

// The least defended of a faction's own sectors that someone plans to invade.
export function weakest(operations, id) {
  const targets = operations.filter(o => o.holder === id && o.faction !== id && o.field)
  const by = new Map(targets.map(o => [o.sector, {sector: o.sector, warships: fleet(o.field, id), time: o.field.time}]))
  return [...by.values()].sort((a, b) => a.warships - b.warships || a.sector.localeCompare(b.sector))[0] ?? null
}

// One campaign per attacking faction and sector. This avoids adding overlapping
// attackers' credit totals to each other when they share a target.
export function campaigns(attempts, transfers, now) {
  const byKey = new Map()
  for (const a of attempts) {
    const key = a.faction + '/' + a.sector
    if (!byKey.has(key)) byKey.set(key, {key, faction: a.faction, sector: a.sector, attempts: []})
    byKey.get(key).attempts.push(a)
  }
  return [...byKey.values()].map(group => {
    const attempts = group.attempts.sort((a, b) => b.launched - a.launched)
    const first = attempts.at(-1).launched, end = attempts[0].ended ?? now
    const total = field => Object.fromEntries(['ships', 'stations', 'credits', 'unpriced']
      .map(k => [k, sum(attempts.map(a => a[field]?.[k] ?? 0))]))
    const changes = Object.entries(transfers ?? {}).filter(([name]) => plain(name) === group.sector)
      .flatMap(([, events]) => events.filter(e => e.time >= first && e.time <= now))
    return {...group, first, end, changes, lost: total('lost'), destroyed: total('destroyed'), defence: total('defenderLost')}
  }).sort((a, b) => b.end - a.end || b.first - a.first)
}

export function scoreboard(attacks) {
  const rows = new Map()
  for (const a of attacks) {
    const row = rows.get(a.faction) ?? rows.set(a.faction, {id: a.faction, launched: 0, active: 0, won: 0, withdrew: 0, other: 0, lost: {ships: 0, stations: 0, credits: 0, unpriced: 0}}).get(a.faction)
    row.launched++
    row[a.outcome === 'active' ? 'active' : WON.includes(a.outcome) ? 'won' : a.outcome === 'withdrew' ? 'withdrew' : 'other']++
    for (const key in row.lost) row.lost[key] += a.lost[key]
  }
  return [...rows.values()].sort((a, b) => b.launched - a.launched || b.won - a.won || a.id.localeCompare(b.id))
}

const REASONS = {ready: 'The force had reached launch strength', expired: 'No claiming station in time', weak: 'The force was too weak',
  invalid: 'The sector was no longer a target', claimed: 'A station can now claim the sector'}
export function timeline(op, stories) {
  const who = shortName(op.faction)
  const steps = (op.steps ?? []).map(({time, phase, reason, timed}) => ({time, timed, own: true, text: {preparing: who + ' starts preparing', attacking: who + ' launches its attack',
    retreating: who + ' withdraws', ended: who + ' ends the operation'}[phase] + (REASONS[reason] ? '. ' + REASONS[reason] + '.' : '')}))
  // The steps already cover intelligence reports.
  const news = stories.filter(s => plain(s.location) === op.sector && s.tag !== 'Intel').map(s => ({time: s.time, timed: true, text: s.title, id: s.id}))
  return [...steps, ...news].sort((a, b) => b.time - a.time)
}

export function invasionStories(stories, channel, sector) {
  return stories.filter(s => s.tag === 'Intel' && (!sector || plain(s.location) === sector) && (!channel || s.channels.includes(channel))).slice(0, 5)
}

// Keep plans that could launch soon on the map. Everything else needs a faction or sector to be picked.
export const notable = op => op.phase !== 'preparing' || ['gathering', 'ready'].includes(readiness(op)?.stage)

const SCORE = 'Strength is X4\'s own score for a force. It is not a number of ships.'
const EXPLAINED = {
  operations: [SCORE, 'Percentages compare the strength in position with the minimum X4 needs to launch. Lighter bars show strength that is assigned but not there yet.',
    'Launch also depends on timing and other orders.'],
  fronts: [SCORE, 'Bars compare the strength each side has assigned to attack the other. Open a front to see its targets.'],
  forces: [SCORE, 'Solid is strength assigned to attack, lighter is defence against specific invasions. Ships on ordinary patrol or without orders are in neither.', 'Larger warships are M, L and XL.'],
  record: ['Each campaign spans the first launch to the last outcome or now. Losses cover the attempts only.', 'Changes of control are listed separately.']
}
export function invasionPanel({$, el, button, hex, changed, state, render, storyRow, openAt, faction, hidden, about}) {
  let data = null, summary = null, scroll = 0
  const open = new Set()
  for (const [view, label] of Object.entries(VIEWS)) {
    const node = button('', () => { Object.assign(state, {planView: view, planSector: ''}); render(); $('planList').scrollTop = 0 }, label)
    node.dataset.view = view
    $('planViews').append(node)
  }

  function filter(sector) {
    if (!state.planSector) scroll = $('planList').scrollTop
    state.planSector = state.planSector === sector ? '' : sector
    render()
    $('planList').scrollTop = state.planSector ? 0 : scroll
    if (matchMedia('(max-width:900px)').matches) $('tools').scrollIntoView()
  }

  const group = text => el('h4', 'riskGroup', text)
  const note = text => el('p', 'riskNote', text)
  const empty = text => el('p', 'lossEmpty', text)
  const line = (label, ...value) => [el('dt', '', label), el('dd', '', ...value)]
  const side = id => el('span', 'planSide', free(id) ? hex(null) : hex(color(id)), holderName(id))
  function bar(parts, peak = 1) {
    const track = el('span', 'riskTrack')
    for (const [id, n, cls] of parts) {
      const part = el('i', cls ?? '')
      part.style.width = 100 * n / peak + '%'
      part.style.background = color(id)
      track.append(part)
    }
    return track
  }
  const worth = side => toll(side) + (side.credits ? ', ' + (side.unpriced ? 'at least ' : '') + compact(side.credits) : '')

  // Strength is the game's assigned score. Local counts are hulls observed separately.
  function balance(op) {
    const {attack, defence, ours, theirs} = comparison(op)
    const cell = (text, cls = '') => el('span', cls, text)
    const measure = (n, format = String) => n == null ? 'Unknown' : format(n)
    const loss = side => !side ? '—' : side.ships || side.stations ? worth(side) : 'None recorded'
    const track = attack != null && defence != null && attack + defence > 0
      ? bar([[op.faction, attack], ...op.guard.map(g => [g.faction, g.strength])], attack + defence) : null
    const grid = el('span', 'planComparison',
      cell(''), cell('Attacker', 'compareHeading'), cell('Defenders', 'compareHeading'),
      cell('Assigned strength'), cell(measure(attack, round)), cell(measure(defence, round)),
      cell('Local warships'), cell(measure(ours)), cell(measure(theirs)),
      ...(op.lost ? [cell('Losses'), cell(loss(op.lost)), cell(loss(op.defenderLost))] : []))
    return [track, grid, op.field ? el('span', 'riskFacts', (op.field.priority ? 'Priority survey ' : 'Local survey ') + clock(op.field.time))
      : op.phase === 'attacking' ? null : el('span', 'riskFacts', 'Local survey unavailable or outdated')]
  }

  function table(op) {
    const {field} = op
    if (!field) return null
    const ids = [op.faction, ...new Set([op.holder, ...op.guard.map(g => g.faction)])].filter((id, i, all) => !free(id) && all.indexOf(id) === i)
    const head = el('tr', '', el('th', '', 'Warships in the sector'), ...Object.values(SIZES).map(s => el('th', '', s)), el('th', '', 'Builders'))
    const rows = ids.map(id => el('tr', '', el('th', '', hex(color(id)), holderName(id)),
      ...Object.keys(SIZES).map(s => el('td', '', String(field.ships[id]?.[s] ?? 0))), el('td', '', String(field.builders[id] ?? 0))))
    const node = el('table', 'planTable', el('thead', '', head), el('tbody', '', ...rows))
    node.append(el('caption', '', 'Fleet survey at ' + clock(field.time) + (field.others ? ' · ' + count(field.others, 'warship') + ' from other factions' : '')))
    return node
  }

  function card(op) {
    const left = remaining(op, data.time)
    const lost = op.destroyed && (op.destroyed.ships || op.destroyed.stations)
      ? el('span', 'riskFacts', shortName(op.faction) + ' destroyed ' + worth(op.destroyed) + ' across all factions') : null
    const node = button('planCard', () => filter(op.sector),
      el('span', 'planWho', side(op.faction), '→', side(op.holder), el('span', 'planClock', op.phase === 'attacking' ? left : 'Withdrawing')),
      el('span', 'planSector', op.sector), el('span', 'phaseLabel', stage(op, data.time)), el('span', 'planNeed', obstacle(op, data.time)),
      op.stake ? el('span', 'planStake', stake(op)) : null, ...balance(op), lost)
    node.style.setProperty('--faction', color(op.faction))
    node.dataset.key = op.faction + op.sector
    return node
  }

  function planRow(op) {
    const r = readiness(op)
    const facts = [stage(op, data.time), r ? 'Strength ' + round(op.force.ready) + ' in position, ' + round(op.force.minimum) + ' needed to launch' : null,
      op.force?.strength > op.force?.ready ? round(op.force.strength) + ' assigned in all' : null,
      op.expedition ? 'Long-range force' : null, op.deadline ? 'Preparation limit ≈ ' + clock(op.deadline) : null].filter(Boolean).join(' · ')
    const node = button('riskRow planRow', () => filter(op.sector),
      el('span', 'riskName', op.sector), el('span', 'riskValue', r ? Math.floor(100 * Math.min(1, r.inPlace)) + '%' : '–'),
      r ? bar([[op.faction, Math.min(1, r.inPlace)], [op.faction, Math.min(1, r.assigned ?? r.inPlace) - Math.min(1, r.inPlace), 'assigned']]) : null,
      el('span', 'riskFacts', side(op.faction), '→', side(op.holder), el('span', '', facts)),
      op.stake ? el('span', 'planStake', stake(op)) : null)
    node.title = obstacle(op, data.time)
    node.dataset.key = op.faction + op.sector
    return node
  }

  function fold(key, label, rows) {
    const node = el('details', 'planFold', el('summary', '', label), ...rows)
    node.open = open.has(key)
    node.ontoggle = () => node.open ? open.add(key) : open.delete(key)
    return node
  }

  function operations() {
    const {attacking, retreating, ready, gathering, early, unknown} = summary
    return [
      ...(attacking.length ? [group('Under attack now'), ...attacking.map(card)] : []),
      ...(ready.length ? [group('Strength threshold met'), ...ready.map(planRow)] : []),
      ...(gathering.length ? [group('Gathering'), ...gathering.map(planRow)] : []),
      ...(retreating.length ? [group('Withdrawing'), ...retreating.map(card)] : []),
      ...(early.length ? [fold('early', count(early.length, 'plan') + ' far from ready', early.map(planRow))] : []),
      ...(unknown.length ? [fold('unknown', count(unknown.length, 'plan') + ' awaiting a current force reading', unknown.map(planRow))] : []),
      ...(summary.all.length ? [] : [empty('No invasion plans' + (faction() ? ' involve ' + fullName(faction()) : '') + '.')])]
  }

  function attackRow(a) {
    const lost = a.lost.ships + a.lost.stations, won = a.destroyed.ships + a.destroyed.stations
    const node = button('riskRow', () => filter(a.sector),
      el('span', 'riskName', hex(color(a.faction)), a.sector), el('span', 'riskValue ' + a.outcome, OUTCOMES[a.outcome]),
      el('span', 'riskFacts', shortName(a.faction) + ' · ' + (a.timed ? '' : 'by ') + clock(a.launched) + (a.ended ? '–' + clock(a.ended) : '') +
        (lost || won ? ' · lost ' + worth(a.lost) + ' · destroyed ' + worth(a.destroyed) : ' · no losses recorded')))
    node.dataset.key = 'attack' + a.faction + a.launched
    return node
  }

  function sectorPage(sector) {
    const reports = data.invasionReports ?? []
    const parts = summary.all.flatMap(op => {
      const beats = timeline(op, reports)
      return [op.phase === 'preparing' ? planRow(op) : card(op), ...(op.phase === 'preparing' ? [el('p', 'planNeed planPad', obstacle(op, data.time)),
          el('div', 'planPad planPrep', ...balance(op))] : []), table(op),
        el('dl', 'riskDetail', ...line('Holder', free(op.holder) ? holderName(op.holder) : fullName(op.holder)),
          ...(op.force ? line('Force', count(op.force.ships, 'lead ship') + ', strength ' + round(op.force.strength) + ' of ' + round(op.force.minimum) + ' needed') : []),
          ...line('Defence', op.guard.length ? op.guard.map(g => shortName(g.faction) + ' assigned ' + count(g.ships, 'lead ship') + ', strength ' + round(g.strength)).join('; ')
            : op.force ? 'No assigned group reported' : 'Awaiting current force survey'),
          ...(op.platforms ? line('Defence platforms', count(op.platforms, 'platform') + ' ordered in response') : [])),
        group('How it unfolded'), el('ol', 'planTimeline', ...beats.map(b => el('li', b.own ? 'own' : '', el('time', '', (b.timed ? '' : 'by ') + clock(b.time)),
          b.id === undefined ? el('span', '', b.text) : button('link', () => openAt(sector, b.id), b.text))))]
    })
    const past = summary.attacks.filter(a => a.outcome !== 'active')
    return [...(parts.length ? parts : [empty('Nobody is planning to invade ' + sector + '.')]),
      ...(past.length ? [group('Earlier attacks'), ...past.map(a => attackRow(a))] : [])]
  }

  function frontRow(pair, war) {
    const {ids: [a, b], key, plans} = pair
    const total = Object.values(pair.strength).includes(null) ? null : sum(Object.values(pair.strength))
    const lines = (b ? [a, b] : [a]).map(id => {
      const own = plans.filter(p => p.faction === id)
      if (!own.length) return holderName(id) + ' plans no attack'
      const at = phase => own.filter(p => p.phase === phase).length
      return holderName(id) + ': ' + [at('attacking') && at('attacking') + ' attacking', at('retreating') && at('retreating') + ' withdrawing',
        at('preparing') && at('preparing') + ' planned'].filter(Boolean).join(', ') + ' · strength ' + round(pair.strength[id])
    })
    const record = b && footing(war, a).rows.find(r => r.them === b)
    const node = fold('front/' + key, '', [el('div', 'planTargets', ...plans.map(p => button('link', () => filter(p.sector), p.sector + ' ' + p.phase)))])
    node.querySelector('summary').append(el('span', 'planWho', side(a), b ? pair.mutual ? '↔' : plans[0].faction === a ? '→' : '←' : '→', side(b ?? 'ownerless'),
      pair.live ? el('span', 'planClock', count(pair.live, 'attack') + ' now') : null),
      total ? bar(Object.entries(pair.strength).map(([id, n]) => [id, n]), total) : '', ...lines.map(text => el('span', 'riskFacts', text)),
      record ? el('span', 'riskFacts', 'Losses in ' + span(state.hours) + ': ' + holderName(a) + ' ' + worth(record.lost) + ' · ' + holderName(b) + ' ' + worth(record.won)) : '')
    return node
  }

  function forceRow(row, peak) {
    const {fleet: ships} = row, weak = weakest(summary.every, row.id)
    const measured = row.attack != null && row.defence != null
    const node = el('div', 'riskRow', el('span', 'riskName', hex(color(row.id)), fullName(row.id)), el('span', 'riskValue', measured ? round(row.attack + row.defence) : 'Unknown'),
      measured ? bar([[row.id, row.attack], [row.id, row.defence, 'assigned']], peak) : null,
      el('span', 'riskFacts', 'Attack ' + round(row.attack) + ' · Defence ' + round(row.defence)),
      ships ? el('span', 'riskFacts', ships.away ? ships.away + ' of ' + count(ships.large, 'larger warship') + ' outside its own space' :
        ships.large ? 'All ' + count(ships.large, 'larger warship') + ' in its own space' : 'No larger warships seen') : null,
      weak ? el('span', 'riskFacts', 'Thinnest target: ', button('link', () => filter(weak.sector), weak.sector), ', ' +
        (weak.warships ? count(weak.warships, 'warship') : 'no warships') + ' seen') : null)
    return node
  }

  function record() {
    const attacks = summary.attacks
    if (!attacks.length) return [empty('No launched invasions on record since ' + clock(data.invasions.since ?? data.time) + '.')]
    const groups = campaigns(attacks, data.invasions.transfers, data.time)
    const totals = scoreboard(attacks).map(row => {
      const decided = row.won + row.withdrew
      return el('div', 'riskRow', el('span', 'riskName', hex(color(row.id)), fullName(row.id)),
        el('span', 'riskValue', decided ? row.won + ' of ' + decided + ' decided attacks won' : 'No decided attacks'),
        el('span', 'riskFacts', [count(row.launched, 'attack') + ' launched', row.active && row.active + ' under way',
          row.withdrew && row.withdrew + ' withdrew', row.other && row.other + ' called off or unknown'].filter(Boolean).join(' · ')))
    })
    const rows = groups.map(c => {
      const duration = Math.max(0, Math.round((c.end - c.first) / 60))
      const lines = [note('Attacker lost ' + worth(c.lost) + ' · defenders lost ' + worth(c.defence)),
        ...c.changes.map(e => note(clock(e.time) + ' · ' + holderName(e.previous) + ' → ' + holderName(e.current))),
        ...c.attempts.map(a => attackRow(a))]
      const node = fold('campaign/' + c.key, '', lines)
      node.classList.add('campaign')
      node.querySelector('summary').append(el('span', 'planWho', side(c.faction), '→', c.sector),
        el('span', 'riskFacts', count(c.attempts.length, 'attempt') + ' · ' + duration + ' min span · ' + OUTCOMES[c.attempts[0].outcome]),
        el('span', 'riskFacts', 'Attacker lost ' + worth(c.lost) + ' · destroyed ' + worth(c.destroyed)))
      return node
    })
    return [group('Campaigns · last 24 game hours'), ...rows, group('Attacking factions'), ...totals]
  }

  function draw(next) {
    data = next
    const sector = state.planSector, channel = faction() ?? ''
    for (const node of $('planViews').children) node.setAttribute('aria-pressed', !sector && node.dataset.view === state.planView)
    if (hidden() || !data.invasions) {
      summary = null
      changed('planStories', null)
      if (!changed('plans', [hidden(), data === demo])) return
      $('planStories').replaceChildren()
      $('planHead').hidden = $('planStories').hidden = true
      $('planSummary').replaceChildren(empty(hidden() ? 'Intelligence reports are hidden. Turn them on below the map.'
        : data === demo ? 'Invasions need a live game.' : 'Waiting for invasion data…'))
      return $('planList').replaceChildren()
    }
    const war = data.war
    if (changed('plans', [data.run, data.invasions, !!data.stale, Math.floor(data.time / 60), sector, channel, state.planView, state.hours, war?.fronts, sector && data.invasionReports])) {
      summary = {...invasionSummary(data.invasions, {channel, sector}), every: data.invasions.operations.map(o => ({...o, sector: plain(o.sector)}))}
      const list = $('planList'), focused = list.contains(document.activeElement) && document.activeElement.dataset.key
      const {attacking, ready} = summary
      const scope = data.invasions.measured ? el('div', 'riskScope', 'Forces at ' + clock(data.invasions.measured)) : null
      const risky = summary.all.filter(o => o.stake && notable(o))
      const old = data.invasions.measured == null || data.time - data.invasions.measured > 600
      $('planSummary').replaceChildren(...[scope, el('h3', '', !sector && state.planView === 'record' ? count(summary.attacks.length, 'attack') + ' recorded' : sector ? attacking.length ? 'Under attack' : 'Not under attack' : attacking.length ? count(attacking.length, 'invasion') + ' under way' : 'No invasions under way'),
        sector ? null : state.planView === 'record' ? el('p', '', 'Observations since ' + clock(data.invasions.since ?? data.time))
          : el('p', '', ready.length ? count(ready.length, 'force') + ' at launch strength' + (ready.length < 4 ? ' · ' + ready.map(o => o.sector).join(', ') : '') : 'No additional force confirmed at launch strength'),
        ...(risky.length ? [el('p', 'planStake', 'Your property is in the path of ' + count(risky.length, 'invasion'))] : []),
        ...(data.stale ? [el('p', '', 'X4 is not sending data. This is how things stood at ' + clock(data.time) + '.')] : []),
        ...(old && !data.stale ? [el('p', '', 'Force survey missing or outdated.')] : []),
        ...(!data.invasions.surveyed && !data.stale ? [el('p', '', 'Local fleet survey missing or outdated.')] : []),
        about('plans' + (sector ? '' : state.planView), ...(sector ? EXPLAINED.operations : EXPLAINED[state.planView]))].filter(Boolean))
      let rows
      if (sector) rows = sectorPage(sector)
      else if (state.planView === 'fronts') {
        const list = fronts(summary.all)
        rows = list.length ? [...list.map(p => frontRow(p, war))] : [empty('No fronts to show.')]
      } else if (state.planView === 'forces') {
        const factions = data.invasions.factions.filter(f => !channel || f.id === channel).sort((a, b) => b.attack + b.defence - a.attack - a.defence)
        const peak = Math.max(1, ...factions.map(f => f.attack + f.defence))
        rows = factions.map(f => forceRow(f, peak))
      } else if (state.planView === 'record') rows = record()
      else rows = operations()
      list.replaceChildren(...rows.filter(Boolean))
      if (focused) [...list.querySelectorAll('button')].find(b => b.dataset.key === focused)?.focus({preventScroll: true})
    }
    const stories = invasionStories(data.invasionReports ?? [], channel, sector)
    if (!changed('planStories', [stories, sector])) return
    $('planHead').hidden = $('planStories').hidden = !stories.length
    $('planStories').replaceChildren(...stories.map(item => storyRow(item, {detail: plain(item.location)})))
  }

  const shown = () => !summary ? [] : state.planSector || faction() ? summary.all : summary.all.filter(notable)
  return {
    draw, filter,
    // The map draws the same plans as the list. Early plans appear once a faction or sector is picked.
    markers: shown,
    reading(sector) {
      const here = shown().filter(o => o.sector === sector)
      return here.length ? {size: 0, id: here[0].faction, text: here.map(o => fullName(o.faction) + ' ' + o.phase + (o.phase === 'attacking' && remaining(o, data.time) ? ', ' + remaining(o, data.time) : '')).join('; ')} : null
    },
    hint: () => !summary ? 'Waiting for invasion data.' : (shown().length ? 'Double rings show attacks, dashes show preparations and dots show withdrawals.' : 'No invasions are close.') +
      (faction() ? '' : ' Select a faction to see every plan.')
  }
}
