// The Invasions page: what each faction is attacking, what it still lacks and what that means for you.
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
  operations: [SCORE, 'Percentages compare the strength in position with the minimum X4 needs to launch. Lighter parts show strength that is assigned but not there yet.',
    'Launch also depends on timing and other orders.'],
  fronts: [SCORE, 'Bars compare the strength each side has assigned to attack the other. Select a front to see its targets.'],
  forces: [SCORE, 'Solid is strength assigned to attack, lighter is defence against specific invasions. Ships on ordinary patrol or without orders are in neither.', 'Larger warships are M, L and XL.'],
  record: ['Each campaign spans the first launch to the last outcome or now. Losses cover the attempts only.', 'Changes of control are listed separately.']
}
export function invasionPanel({$, el, button, hex, changed, state, render, storyRow, openAt, openProfile, faction, hidden, write, narrow, picked, pick, who, bar, meter, duel, table, link, links, section, gauge, rows, facts, versus}) {
  let data = null, summary = null, focus = '', last = null
  const open = new Set()
  for (const [view, label] of Object.entries(VIEWS)) {
    const node = button('', () => { state.planView = view; state.planSector = ''; $('planList').scrollTop = 0; render() }, label)
    node.dataset.view = view
    $('planViews').append(node)
  }
  // Targets are sectors, so a sector always brings up its operations. Without it, the page returns as it was.
  let above = 0
  function filter(sector) {
    if (!state.planSector) above = $('planList').scrollTop
    state.planSector = state.planSector === sector ? '' : sector
    render()
    $('planList').scrollTop = state.planSector ? 0 : above
  }

  const muted = text => el('span', 'muted', text)
  const side = id => free(id) ? el('span', 'who', hex(null), el('span', '', holderName(id))) : who(id, holderName(id))
  const worth = side => toll(side) + (side.credits ? ', ' + (side.unpriced ? 'at least ' : '') + compact(side.credits) : '')
  const short = n => compact(n).replace(' Cr', '')
  const lost = side => !side || !(side.ships || side.stations) ? muted('–') : side.credits ? (side.unpriced ? '≥ ' : '') + short(side.credits) : toll(side)
  const place = name => link(name, () => { if (state.planSector !== name) filter(name) }, 'sector/' + name)
  const pale = id => { const tint = color(id); return /^#......$/.test(tint) ? tint + '66' : tint }
  const strength = (id, now, all) => bar([[now, color(id), 'In position'], [Math.max(0, all - now), pale(id), 'Assigned']])

  function outcome(a) {
    const part = side => side.ships || side.stations
    return el('li', '', el('time', '', (a.timed ? '' : 'by ') + clock(a.launched)), el('span', '', el('b', '', OUTCOMES[a.outcome]), a.ended ? ' at ' + clock(a.ended) : '',
      part(a.lost) || part(a.destroyed) ? '. Lost ' + worth(a.lost) + ', destroyed ' + worth(a.destroyed) + '.' : '. No losses recorded.'))
  }

  function shipTable(op) {
    const {field} = op
    if (!field) return el('p', 'fine', op.phase === 'attacking' ? 'Waiting for an updated local ship count.' : 'Local survey unavailable or outdated.')
    const ids = [op.faction, op.holder, ...op.guard.map(g => g.faction)].filter((id, i, all) => !free(id) && all.indexOf(id) === i)
    const cell = n => n ? String(n) : muted('0')
    return section(['Warships in the sector', el('small', '', 'Survey at ' + clock(field.time))],
      table([{name: 'Faction', width: 'minmax(0,1fr)', cls: 'name'}, ...Object.values(SIZES).map(size => ({name: size, width: '2.6rem', cls: 'r'})), {name: 'Builders', width: '4.4rem', cls: 'r'}],
        ids.map(id => ({key: 'field/' + id, cells: [side(id), ...Object.keys(SIZES).map(size => cell(field.ships[id]?.[size])), cell(field.builders[id])]})), 'small'),
      field.others ? el('p', 'fine', count(field.others, 'warship') + ' from other factions.') : null)
  }

  function operation(op) {
    const {attack, defence, ours, theirs} = comparison(op), measure = (n, format = String) => n == null ? 'Unknown' : format(n)
    const r = readiness(op), left = remaining(op, data.time), reports = data.invasionReports ?? [], beats = timeline(op, reports)
    const past = summary.past.filter(a => a.sector === op.sector && a.outcome !== 'active')
    const ahead = (a, b) => a == null || b == null || a === b ? null : a > b ? 0 : 1
    return {top: [el('p', 'kicker', side(op.faction), '→', side(op.holder), left ? el('span', 'end', left) : null), el('h1', '', op.sector),
        el('p', 'text', obstacle(op, data.time)), op.stake ? el('p', 'stake', stake(op)) : null],
      rest: [versus([
          [measure(attack, round), 'Assigned strength', measure(defence, round), ahead(attack, defence)], [measure(ours), 'Warships seen there', measure(theirs), ahead(ours, theirs)],
          op.lost && (op.lost.ships || op.lost.stations || op.defenderLost?.ships || op.defenderLost?.stations) && [lost(op.lost), 'Lost, Cr', lost(op.defenderLost), null]].filter(Boolean)),
        op.destroyed && (op.destroyed.ships || op.destroyed.stations) ? el('p', 'text', shortName(op.faction) + ' destroyed ' + worth(op.destroyed) + ' across all factions.') : null,
        shipTable(op),
        facts([['Stage', stage(op, data.time)], ['Holder', free(op.holder) ? holderName(op.holder) : fullName(op.holder)],
          op.force && ['Force', count(op.force.ships, 'lead ship') + ', strength ' + round(op.force.strength) + '. It needs ' + round(op.force.minimum) + ' to launch.'],
          r && op.phase === 'preparing' && ['In position', 'Strength ' + round(op.force.ready) + ' of ' + round(op.force.minimum)],
          op.deadline && op.phase === 'preparing' && ['Time limit', 'Preparation ends around ' + clock(op.deadline)], op.expedition && ['Range', 'Long-range force'],
          ['Defence', op.guard.length ? op.guard.map(g => shortName(g.faction) + ' assigned ' + count(g.ships, 'lead ship') + ', strength ' + round(g.strength)).join('; ')
            : op.force ? 'No assigned group reported' : 'Awaiting current force survey'],
          op.platforms && ['Platforms', count(op.platforms, 'defence platform') + ' ordered in response']]),
        beats.length ? section('How it unfolded', el('ol', 'beats', ...beats.slice(0, 14).map(b => el('li', '', el('time', '', (b.timed ? '' : 'by ') + clock(b.time)),
          b.id === undefined ? el('span', '', b.text) : link(b.text, () => openAt(op.sector, b.id), 'beat/' + b.id))))) : null,
        past.length ? section('Earlier attacks here', el('ol', 'beats', ...past.slice(0, 8).map(a => {
          const node = outcome(a)
          node.lastChild.prepend(shortName(a.faction) + ': ')
          return node
        }))) : null,
        links(link(shortName(op.faction) + ' profile', () => openProfile(op.faction), 'profile/' + op.faction), !free(op.holder) && op.holder !== 'player' && link(shortName(op.holder) + ' profile', () => openProfile(op.holder), 'profile/' + op.holder))]}
  }

  const keyOf = op => op.faction + '/' + op.sector
  function operations(sector) {
    const {attacking, retreating, ready, gathering, early, unknown} = summary
    // Plans that are far from ready stay folded until a faction or sector is picked.
    const quiet = [['early', count(early.length, 'plan') + ' far from ready', early], ['unknown', count(unknown.length, 'plan') + ' awaiting a force reading', unknown]]
      .filter(([, , list]) => list.length).map(([key, label, list]) => ({key, label, list, open: open.has(key) || !!sector}))
    const groups = [['Under attack now', attacking], ['Ready to launch', ready], ['Gathering', gathering], ['Withdrawing', retreating]].filter(([, list]) => list.length)
    const listed = [...groups.flatMap(([, list]) => list), ...quiet.filter(q => q.open).flatMap(q => q.list)]
    const id = picked('plans', listed.map(keyOf)), shown = listed.find(op => keyOf(op) === id)
    focus = shown?.sector ?? sector
    const line = op => {
      const r = readiness(op), {attack, defence} = comparison(op), left = remaining(op, data.time), now = Math.min(1, r?.inPlace ?? 0)
      return {key: keyOf(op), open: op === shown, pick: () => pick('plans', keyOf(op), op === shown), title: obstacle(op, data.time),
        cells: [[el('span', '', op.sector), op.stake ? el('span', 'you', 'You') : null], [side(op.faction), muted('→'), side(op.holder)], stage(op, data.time),
          op.phase !== 'preparing' ? left || muted('–') : r ? el('span', 'meter', el('b', '', Math.floor(100 * now) + '%'), strength(op.faction, now, Math.min(1, r.assigned ?? r.inPlace))) : muted('Unknown'),
          attack == null ? muted('–') : round(attack) + ' – ' + (defence == null ? '?' : round(defence)), lost(op.lost)],
        note: [shortName(op.faction) + ' → ' + holderName(op.holder), stage(op, data.time)].join(' · ')}
    }
    const past = summary.attacks.filter(a => a.outcome !== 'active')
    return {columns: [{name: 'Target', width: 'minmax(0,1.3fr)', cls: 'name'}, {name: 'Attacker and holder', width: 'minmax(13.4rem,1.5fr)', cls: 'flow'}, {name: 'Stage', width: 'minmax(0,1.4fr)', cls: 'wrap'},
        {name: 'In position or time left', width: 'minmax(0,1.1fr)', cls: 'val'}, {name: 'Strength', width: '5.6rem', cls: 'r opt'}, {name: 'Lost, Cr', width: '5rem', cls: 'r opt'}],
      rows: [...groups.flatMap(([label, list]) => [{group: label}, ...list.map(line)]), ...quiet.flatMap(q => [sector ? {group: q.label}
        : {group: q.label, open: q.open, toggle: () => { open.has(q.key) ? open.delete(q.key) : open.add(q.key); render() }}, ...(q.open ? q.list.map(line) : [])])],
      none: sector ? 'Nobody is planning to invade ' + sector + '.' : 'No invasion plans' + (faction() ? ' involve ' + fullName(faction()) : '') + '.',
      body: sector && !shown && past.length ? [section('Earlier attacks here', el('ol', 'beats', ...past.map(outcome)))] : [], ...(shown && operation(shown))}
  }

  function frontPage(war) {
    const list = fronts(summary.all), id = picked('fronts', list.map(p => p.key)), shown = list.find(p => p.key === id)
    const amount = pair => Object.values(pair.strength).includes(null) ? null : Object.values(pair.strength)
    const at = (pair, id, phase) => pair.plans.filter(p => p.faction === id && p.phase === phase).length
    const arrow = pair => !pair.ids[1] ? '→' : pair.mutual ? '↔' : pair.plans[0].faction === pair.ids[0] ? '→' : '←'
    const peak = Math.max(1, ...list.flatMap(p => amount(p) ?? []))
    const detail = pair => {
      const {ids: [a, b], plans} = pair, record = b && footing(war, a).rows.find(r => r.them === b)
      const own = id => {
        const list = plans.filter(p => p.faction === id)
        return list.length ? [['attacking', 'attacking'], ['retreating', 'withdrawing'], ['preparing', 'planned']].filter(([phase]) => at(pair, id, phase)).map(([phase, text]) => at(pair, id, phase) + ' ' + text).join(', ') : 'No attack planned'
      }
      return {top: [el('h1', 'pair', side(a), muted(arrow(pair)), side(b ?? 'ownerless')), el('p', 'text', pair.live ? count(pair.live, 'attack') + ' under way.' : pair.near ? count(pair.near, 'attack') + ' close to launch.' : 'No attack is close to launch.')],
        rest: [facts([[holderName(a), own(a) + '. Strength ' + round(pair.strength[a])], b && [holderName(b), own(b) + (pair.strength[b] === undefined ? '.' : '. Strength ' + round(pair.strength[b]))],
            record && ['Losses', 'In ' + span(state.hours) + ': ' + holderName(a) + ' ' + worth(record.lost) + ', ' + holderName(b) + ' ' + worth(record.won)]]),
          section('Targets', el('ul', 'rows', ...plans.map(p => el('li', 'target', side(p.faction), place(p.sector), el('span', 'text', stage(p, data.time)))))) ]}
    }
    return {columns: [{name: 'Front', width: 'minmax(0,1.6fr)', cls: 'name'}, {name: 'Assigned strength', width: 'minmax(0,1.6fr)', cls: 'bar'}, {name: 'Attacks now', width: '6.2rem', cls: 'val r'}, {name: 'Close to launch', width: '7rem', cls: 'r'}, {name: 'All plans', width: '5rem', cls: 'r opt'}],
      rows: list.map(pair => {
        const {ids: [a, b], key} = pair, n = id => pair.strength[id] ?? 0, known = amount(pair)
        return {key: 'front/' + key, open: pair === shown, pick: () => pick('fronts', key, pair === shown),
          cells: [el('span', 'pair', side(a), muted(arrow(pair)), side(b ?? 'ownerless')), known ? el('span', 'exchange', el('b', '', round(n(a))), b ? duel([a, n(a)], [b, n(b)]) : bar([[n(a) / peak, color(a)]]), el('span', '', b ? round(n(b)) : '')) : muted('Strength unknown'),
            pair.live ? String(pair.live) : muted('0'), pair.near ? String(pair.near) : muted('0'), String(pair.plans.length)],
          note: [pair.live && count(pair.live, 'attack') + ' under way', pair.near && pair.near + ' close to launch', count(pair.plans.length, 'plan')].filter(Boolean).join(' · ')}
      }), none: 'No fronts to show.', ...(shown && detail(shown))}
  }

  function forcePage(channel) {
    const list = data.invasions.factions.filter(f => !channel || f.id === channel).sort((a, b) => b.attack + b.defence - a.attack - a.defence)
    const peak = Math.max(1, ...list.map(f => f.attack + f.defence)), id = picked('forces', list.map(f => f.id), channel), shown = list.find(f => f.id === id)
    const detail = row => {
      const weak = weakest(summary.every, id), plans = summary.every.filter(op => op.faction === id), {fleet: ships} = row
      const most = Math.max(1, ...plans.map(p => p.force?.strength ?? 0))
      return {top: [el('p', 'kicker', who(id)), el('h1', '', row.attack == null || row.defence == null ? 'Strength unknown' : 'Strength ' + round(row.attack + row.defence)), el('p', 'text', 'Attack ' + round(row.attack) + ', defence ' + round(row.defence) + '.')],
        rest: [facts([ships && ['Larger ships', ships.away ? ships.away + ' of ' + count(ships.large, 'larger warship') + ' outside its own space' : ships.large ? 'All ' + count(ships.large, 'larger warship') + ' in its own space' : 'None seen'],
            weak && ['Thinnest target', place(weak.sector), ', ' + (weak.warships ? count(weak.warships, 'warship') : 'no warships') + ' seen']]),
          plans.length ? section('Its plans', rows(plans.sort((a, b) => (b.force?.strength ?? 0) - (a.force?.strength ?? 0)).slice(0, 8).map(p => gauge(place(p.sector), (p.force?.strength ?? 0) / most, round(p.force?.strength), color(id))))) : el('p', 'text', 'It plans no attack.'),
          links(link('Faction profile', () => openProfile(id), 'profile/' + id))]}
    }
    return {columns: [{name: 'Faction', width: 'minmax(0,1.3fr)', cls: 'name'}, {name: 'Strength', width: 'minmax(0,2fr)', cls: 'val'}, {name: 'Attack', width: '5rem', cls: 'r'}, {name: 'Defence', width: '5rem', cls: 'r'}, {name: 'Thinnest target', width: 'minmax(0,1.2fr)', cls: 'opt'}],
      rows: list.map(row => {
        const known = row.attack != null && row.defence != null, weak = weakest(summary.every, row.id)
        return {key: 'force/' + row.id, open: row === shown, pick: () => pick('forces', row.id, row === shown),
          cells: [who(row.id), known ? el('span', 'meter', el('b', '', round(row.attack + row.defence)), strength(row.id, row.attack / peak, (row.attack + row.defence) / peak)) : muted('Unknown'), round(row.attack), round(row.defence), weak ? weak.sector : muted('–')],
          note: 'Attack ' + round(row.attack) + ' · defence ' + round(row.defence)}
      }), none: 'No force readings yet.', ...(shown && detail(shown))}
  }

  function record() {
    const {attacks} = summary, groups = campaigns(attacks, data.invasions.transfers, data.time), id = picked('record', groups.map(c => c.key)), shown = groups.find(c => c.key === id)
    focus = shown?.sector ?? ''
    const board = scoreboard(attacks), most = Math.max(1, ...board.map(row => row.launched)), minutes = c => Math.max(0, Math.round((c.end - c.first) / 60)) + ' min'
    return {columns: [{name: 'Target', width: 'minmax(0,1.3fr)', cls: 'name'}, {name: 'Attacker', width: 'minmax(0,1fr)'}, {name: 'Latest outcome', width: 'minmax(0,1.3fr)', cls: 'val'}, {name: 'Attempts', width: '5rem', cls: 'r'}, {name: 'Span', width: '5.4rem', cls: 'r opt'},
        {name: 'Lost, Cr', width: '5.2rem', cls: 'r opt'}, {name: 'Destroyed, Cr', width: '6.6rem', cls: 'r opt'}],
      rows: groups.map(c => ({key: 'campaign/' + c.key, open: c === shown, pick: () => pick('record', c.key, c === shown),
        cells: [c.sector, side(c.faction), OUTCOMES[c.attempts[0].outcome], String(c.attempts.length), minutes(c), lost(c.lost), lost(c.destroyed)],
        note: shortName(c.faction) + ' · ' + count(c.attempts.length, 'attempt') + ' in ' + minutes(c)})),
      none: 'No launched invasions on record since ' + clock(data.invasions.since ?? data.time) + '.',
      body: board.length ? [el('h3', 'group', 'Attacking factions'), table([{name: 'Faction', width: 'minmax(0,1.3fr)', cls: 'name'}, {name: 'Attacks', width: 'minmax(0,1.6fr)', cls: 'val'}, {name: 'Won', width: '7rem', cls: 'r'}, {name: 'Withdrew', width: '5.4rem', cls: 'r opt'}, {name: 'Under way', width: '5.6rem', cls: 'r opt'}, {name: 'Called off', width: '5.6rem', cls: 'r opt'}],
        board.map(row => {
          const decided = row.won + row.withdrew
          return {key: 'board/' + row.id, cells: [who(row.id), meter(String(row.launched), row.launched / most, color(row.id)), decided ? row.won + ' of ' + decided : muted('None decided'), ...[row.withdrew, row.active, row.other].map(n => n ? String(n) : muted('0'))],
            note: decided ? row.won + ' of ' + decided + ' decided attacks won' : 'No decided attacks'}
        }))] : [],
      ...(shown && {top: [el('p', 'kicker', side(shown.faction)), el('h1', '', shown.sector), el('p', 'text', OUTCOMES[shown.attempts[0].outcome] + ' after ' + count(shown.attempts.length, 'attempt') + ' in ' + minutes(shown) + '.')],
        rest: [facts([['Attacker lost', worth(shown.lost)], ['Defenders lost', worth(shown.defence)], ['Destroyed in all', worth(shown.destroyed)]]),
          section('Attempts', el('ol', 'beats', ...shown.attempts.map(outcome))),
          shown.changes.length ? section('Changes of control', el('ol', 'beats', ...shown.changes.map(e => el('li', '', el('time', '', clock(e.time)), el('span', '', holderName(e.previous) + ' to ' + holderName(e.current)))))) : null]})}
  }

  function draw(next) {
    data = next
    const sector = state.planSector, channel = faction() ?? '', view = sector ? 'operations' : state.planView
    for (const node of $('planViews').children) node.setAttribute('aria-pressed', node.dataset.view === view)
    if (hidden() || !data.invasions) {
      summary = null
      focus = ''
      if (changed('plans', [hidden(), data === demo])) write('plan', {lines: [hidden() ? 'Intelligence reports are hidden. Turn them on below the map.'
        : data === demo ? 'This page needs a live game.' : 'Waiting for invasion data…']}, {moved: true})
      return
    }
    const war = data.war
    if (!changed('plans', [data.run, data.invasions, !!data.stale, Math.floor(data.time / 60), sector, channel, view, state.hours, war?.fronts, state.picks, narrow.matches, [...open], data.invasionReports])) return
    const spot = [view, sector, channel].join('|'), moved = spot !== last
    last = spot
    const every = data.invasions.operations.map(o => ({...o, sector: plain(o.sector)}))
    summary = {...invasionSummary(data.invasions, {channel, sector}), every, past: data.invasions.attacks.map(a => ({...a, sector: plain(a.sector)})).reverse()}
    focus = sector
    const {attacking, ready} = summary, risky = summary.all.filter(o => o.stake && notable(o))
    const old = data.invasions.measured == null || data.time - data.invasions.measured > 600
    const page = view === 'fronts' ? frontPage(war) : view === 'forces' ? forcePage(channel) : view === 'record' ? record() : operations(sector)
    // Intelligence reports about the open sector, or the latest ones.
    const stories = invasionStories(data.invasionReports ?? [], channel, focus)
    if (stories.length && page.rest) page.rest = [...page.rest, section('Invasion reports', el('div', 'stories', ...stories.map(item => storyRow(item, {action: () => openAt(plain(item.location), item.id), detail: plain(item.location)}))))]
    write('plan', {...page, scope: data.invasions.measured ? 'Forces at ' + clock(data.invasions.measured) : null,
      title: view === 'record' ? count(summary.attacks.length, 'attack') + ' recorded' : sector ? attacking.length ? 'Under attack' : 'Not under attack' : attacking.length ? count(attacking.length, 'invasion') + ' under way' : 'No invasions under way',
      lines: [view === 'record' ? 'Observations since ' + clock(data.invasions.since ?? data.time) + '. Campaigns cover the last 24 game hours.'
          : sector ? null : ready.length ? count(ready.length, 'force') + ' at launch strength' + (ready.length < 4 ? ': ' + ready.map(o => o.sector).join(', ') : '') + '.' : 'No other force is confirmed at launch strength.',
        risky.length ? el('span', 'stake', 'Your property is in the path of ' + count(risky.length, 'invasion') + '.') : null,
        data.stale ? 'X4 is not sending data. This is how things stood at ' + clock(data.time) + '.' : null,
        old && !data.stale ? 'Force survey missing or outdated.' : null, !data.invasions.surveyed && !data.stale ? 'Local fleet survey missing or outdated.' : null],
      about: EXPLAINED[view]}, {moved, key: view})
  }

  const shown = () => !summary ? [] : state.planSector || faction() ? summary.all : summary.all.filter(op => notable(op) || op.sector === focus)
  return {
    draw, filter, focus: () => focus,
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
