// The Combat and Trade pages built on strategy.py: strength, wars, territory, economies and trade opportunities.
import {amount, blocs, clock, code, color, compact, demo, fullName, plain, shortName, span} from './feed.mjs'
import {times} from './risk.mjs'
import {FOES, profile} from './profile.mjs'
import {spark} from './trend.mjs'

export const count = (n, one, many = one + 's') => n.toLocaleString('en-US') + ' ' + (n === 1 ? one : many)
const sum = values => values.reduce((a, b) => a + b, 0)
const together = names => names.length < 2 ? names.join('') : names.slice(0, -1).join(', ') + ' and ' + names.at(-1)
// The short names of minor factions only work before a noun.
export const title = id => Object.hasOwn(blocs, id) ? shortName(id) : fullName(id)
const SIZES = ['S', 'M', 'L', 'XL']
export const ships = power => power?.combat ? sum(power.combat) : null
export const sizes = list => list.map((n, i) => n && n.toLocaleString('en-US') + ' ' + SIZES[i]).filter(Boolean).reverse().join(' · ')

// With intelligence hidden, tell no more than a passing pilot could guess.
function roughCount(n) {
  if (n < 10) return n ? 1 : 0
  const step = 10 ** (String(n).length - 1)
  return Math.round(n / step) * step
}
export const rough = n => !n ? 'none seen' : n < 10 ? 'a few' : 'about ' + roughCount(n).toLocaleString('en-US')

// Two surveys never agree exactly, because ships move while they run. Report only a clear difference.
export function change(power, compared) {
  const now = ships(power)
  if (now == null || power.earlier == null || compared == null) return ''
  const gap = now - power.earlier
  if (Math.abs(gap) <= Math.max(5, .03 * power.earlier)) return ''
  return 'About ' + Math.abs(gap).toLocaleString('en-US') + (gap > 0 ? ' more than at ' : ' fewer than at ') + clock(compared)
}

// How much of a faction's combat losses its shipyard deliveries made up for, by value.
// Some factions have no shipyard: their ships simply appear, so nothing can be measured.
export function replacement(power, since) {
  if (since == null) return {text: 'Not measured yet'}
  if (!power?.supplied) return {text: 'No shipyard deliveries on record'}
  const [gained, lost, unpriced] = power.replaced ?? [0, 0, 0]
  if (power.unpricedDeliveries || (unpriced && !lost)) return {text: 'Incomplete valuations'}
  if (!lost && power.lost?.combat) return {text: 'All losses predate the measured period'}
  if (!lost) return {text: gained ? 'No combat ships lost' : 'No combat ships lost or delivered'}
  const rate = gained / lost
  // An upper bound can be displayed, but cannot establish an advantage.
  if (unpriced) return {text: 'up to ' + Math.ceil(gained * 100 / lost).toLocaleString('en-US') + '%'}
  return {rate, text: rate > 10 ? 'over 1,000%' : Math.round(rate * 100) + '%'}
}

// The bar ends at 150%, so a surplus stays visible beyond the mark at 100%.
export const GOAL = 1.5
export const recovery = rate => rate == null ? [] : [[Math.min(rate, 1) / GOAL, false], [Math.max(0, Math.min(rate, GOAL) - 1) / GOAL, true]]

// The order of War footing: the faction you follow first, otherwise the side that lost more.
export const inOrder = (sides, id) => Object.keys(sides).sort((a, b) => id in sides ? (b === id) - (a === id) : sides[b].credits - sides[a].credits)
export const combatLosses = lost => count(lost.combat, 'combat ship') + (lost.combatCredits
  ? ' worth ' + (lost.combatUnpriced ? 'at least ' : '') + compact(lost.combatCredits) : ' of unknown value')

// Every measure stands on its own. Losses alone cannot show who is winning.
export function measures({sides}, powers, {since, secret}) {
  const [a, b] = Object.keys(sides), [x, y] = [sides[a], sides[b]]
  const missing = side => (side.combatUnpriced ?? side.unpriced) || (side.combat && !side.combatCredits)
  const value = side => side.combatCredits ? (missing(side) ? '≥ ' : '') + compact(side.combatCredits) : side.combat ? 'Unpriced' : 'None'
  const rows = [
    {label: 'Sectors taken from the other', short: 'territory', sizes: [x.taken, y.taken], more: true},
    {label: 'Stations lost', short: 'stations', sizes: [x.stations, y.stations]},
    {label: 'Capital warships lost', short: 'capital ships', sizes: [x.capitals, y.capitals]},
    {label: 'Combat ships lost', short: 'combat losses', sizes: [x, y].map(s => missing(s) ? null : s.combatCredits),
      text: [value(x), value(y)], margin: 1.25}
  ]
  if (!secret) {
    const [p, q] = [replacement(powers[a], since), replacement(powers[b], since)]
    rows.push({label: 'Combat losses replaced, in all wars', short: 'replacements', sizes: [p.rate ?? null, q.rate ?? null],
      text: [p.text, q.text], more: true, margin: 1.25})
  }
  return rows.map(({label, short, sizes: [m, n], text, more, margin = 1}) => {
    const apart = m != null && n != null && m !== n && Math.max(m, n) >= Math.min(m, n) * margin
    return {label, short, text: text ?? [m, n].map(v => v ? String(v) : 'None'), ahead: !apart ? null : (m > n) === !!more ? a : b}
  })
}
export function standing(war, rows) {
  const [a, b] = Object.keys(war.sides)
  const leads = id => rows.filter(r => r.ahead === id).map(r => r.short)
  const [mine, theirs] = [leads(a), leads(b)]
  if (!mine.length && !theirs.length) return 'Nothing separates them yet'
  if (mine.length && theirs.length) {
    return [[a, mine], [b, theirs]].sort((x, y) => y[1].length - x[1].length)
      .map(([id, list]) => title(id) + ' ahead on ' + together(list)).join('. ')
  }
  const [id, list] = mine.length ? [a, mine] : [b, theirs]
  return title(id) + ' ahead on ' + together(list)
}
export const warKey = war => Object.keys(war.sides).sort().join('+')

// A missing rating is a gap in the data. It never means that a sector is safe.
export function danger(need, rated) {
  if (need.risk) return times(need.risk) + ' the average risk'
  return (rated ? 'Insufficient risk data' : 'Risk not measured yet') +
    (need.lost ? ' · ' + count(need.lost, 'civilian ship') + ' lost here' : '')
}
// Beside a row there is only room for what sets it apart. The mark is explained once, above the list.
export const UNRATED = '?'
export const hazard = need => [need.risk ? times(need.risk) + ' the average risk' : '', need.lost ? count(need.lost, 'civilian ship') + ' lost here' : ''].filter(Boolean).join(' · ')
// Names come in the language of the game. Accents, spaces and signs should not matter.
const folded = text => text.normalize('NFD').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '')
const TESTS = {
  owner: (n, id) => n.owner === id,
  sector: (n, name) => plain(n.sector) === name,
  ware: (n, id) => n.id === id,
  search: (n, text) => folded(n.ware).includes(folded(text)),
  credits: (n, least) => n.credits >= least,
  units: (n, least) => n.units >= least,
  // Unrated destinations stay in the list, marked. Missing data is no reason to call a place dangerous.
  calm: n => !(n.risk > 1)
}
// An empty filter lets everything through.
const passes = (n, filters, skip) => Object.entries(filters).every(([key, value]) => !value || key === skip || TESTS[key](n, value))
export function opportunities(strategy, filters) {
  const open = strategy.needs.filter(n => strategy.foes[n.owner] !== 'all' && n.owner !== 'player')
  const rows = open.filter(n => passes(n, filters))
  // How many each choice in a menu would leave, with the other filters as they are.
  const tally = (key, of) => {
    const found = {}
    for (const n of open) if (passes(n, filters, key)) found[of(n)] = (found[of(n)] ?? 0) + 1
    return found
  }
  const wares = new Map()
  for (const n of rows) {
    const w = wares.get(n.id) ?? wares.set(n.id, {id: n.id, name: n.ware, credits: 0, units: 0, stations: 0, sectors: new Map()}).get(n.id)
    w.credits += n.credits
    w.units += n.units
    w.stations++
    w.sectors.set(plain(n.sector), (w.sectors.get(plain(n.sector)) ?? 0) + n.credits)
  }
  return {rows, total: open.length, rated: open.some(n => n.risk), owners: tally('owner', n => n.owner), sectors: tally('sector', n => plain(n.sector)),
    hostile: strategy.needs.filter(n => strategy.foes[n.owner] === 'all' && passes(n, filters)).length,
    wares: [...wares.values()].sort((a, b) => b.credits - a.credits || a.name.localeCompare(b.name))}
}

// What each sector saw, over every war given. One sector can hold several pairs of opponents.
export function battlefields(wars) {
  const places = new Map()
  for (const war of wars) {
    const sides = Object.keys(war.sides)
    for (const name of war.sectors) {
      const lost = war.losses?.[name] ?? [0, 0], credits = sum(lost)
      const place = places.get(plain(name)) ?? places.set(plain(name), {credits: 0, by: {}, wars: []}).get(plain(name))
      place.credits += credits
      sides.forEach((id, i) => { place.by[id] = (place.by[id] ?? 0) + lost[i] })
      place.wars.push({sides, credits})
    }
  }
  for (const place of places.values()) place.wars.sort((a, b) => b.credits - a.credits)
  return places
}

// Everyone the game or the records name. The rest are labels for ships without a faction.
const NOBODY = ['ownerless', 'civilian', 'criminal', 'smuggler', 'outlaw', 'visitor']
export function directory({powers, factions, owners, organization}, query = '') {
  const wanted = folded(query)
  const names = id => [fullName(id), shortName(id), code(id), id, id === 'player' ? organization ?? '' : ''].map(folded)
  const found = [...new Set([...factions.map(f => f.id), ...Object.keys(powers), ...Object.values(owners)])]
    .filter(id => !NOBODY.includes(id) && names(id).some(name => name.includes(wanted)))
  const exact = id => !!wanted && folded(code(id)) === wanted, held = id => powers[id]?.sectors ?? 0
  const major = id => factions.some(f => f.id === id)
  found.sort((a, b) => exact(b) - exact(a) || held(b) - held(a) || fullName(a).localeCompare(fullName(b)))
  return {major: found.filter(major), other: found.filter(id => !major(id))}
}

const RANKS = {short: ['By shortages', p => p.short.credits], traders: ['By trade fleet', p => p.traders ?? 0],
  built: ['By ships built', p => p.built.credits]}
export function economies(powers, rank, secret = false) {
  const worth = RANKS[secret ? 'short' : rank][1]
  return Object.entries(powers).filter(([, p]) => p.short.stations || p.traders >= 10 || (!secret && p.built.ships))
    .sort(([a, p], [b, q]) => worth(q) - worth(p) || q.short.credits - p.short.credits || a.localeCompare(b))
}

const VIEWS = {strength: {fleets: 'Fleets', replacement: 'Replacement'}, supply: {stations: 'Stations', wares: 'Wares'}}
const SHOWN = {wars: 20, supply: 60}
const units = n => n.toLocaleString('en-US') + ' units'
// The first choice of each menu is no limit at all.
const LEAST = {credits: [5e5, 1e6, 2e6, 5e6, 1e7, 5e7], units: [1e3, 5e3, 1e4, 2e4, 5e4]}

export function pagesPanel(tools) {
  const {$, el, button, hex, mix, changed, state, render, openProfile, hidden, holder, about} = tools
  let marks = new Map(), hint = '', place = null
  // A filter outlives the last shortage of its ware.
  const wareNames = {}
  for (const [value, [label]] of Object.entries(RANKS)) {
    const node = el('option', '', label)
    node.value = value
    $('pageRank').append(node)
  }
  $('pageRank').onchange = () => { state.pageRank = $('pageRank').value; render() }
  const narrow = next => { state.trade = {...state.trade, ...next}; $('pageList').scrollTop = 0; render() }
  // One field, for whichever page is open. A search replaces the ware picked before it.
  $('pageSearch').oninput = () => {
    if (state.directory) { state.search = $('pageSearch').value; render() }
    else narrow({search: $('pageSearch').value.trim(), ware: ''})
  }
  $('pageMenus').onclick = () => { state.menus = !state.menus; render() }
  $('tradeOwner').onchange = () => tools.pickOperator($('tradeOwner').value)
  $('tradeSector').onchange = () => { state.pageSector = $('tradeSector').value; render() }
  $('tradeCredits').onchange = () => narrow({credits: Number($('tradeCredits').value)})
  $('tradeUnits').onchange = () => narrow({units: Number($('tradeUnits').value)})
  $('tradeCalm').onchange = () => narrow({calm: !!$('tradeCalm').value})
  // Do not rebuild a menu while someone may be reading it.
  function menu(id, value, options) {
    const node = $(id)
    if (document.activeElement !== node && changed(id, options)) node.replaceChildren(...options.map(([key, label]) => {
      const option = el('option', '', label)
      option.value = key
      return option
    }))
    node.value = String(value)
  }
  function drawMenus({owners, sectors, rated}, owner, sector) {
    const {credits, units: least, calm} = state.trade
    const listed = (found, picked, name) => Object.entries(picked && !(picked in found) ? {...found, [picked]: 0} : found)
      .map(([key, n]) => [key, name(key) + ' (' + n + ')']).sort((a, b) => a[1].localeCompare(b[1]))
    menu('tradeOwner', owner, [['', 'Any operator'], ...listed(owners, owner, fullName)])
    menu('tradeSector', sector, [['', 'Any sector'], ...listed(sectors, sector, name => name)])
    menu('tradeCredits', credits || '', [['', 'Any value'], ...LEAST.credits.map(n => [String(n), 'At least ' + compact(n)])])
    menu('tradeUnits', least || '', [['', 'Any amount'], ...LEAST.units.map(n => [String(n), 'At least ' + units(n)])])
    menu('tradeCalm', calm ? '1' : '', [['', 'Any risk'], ['1', 'No riskier than average']])
    $('tradeCalm').hidden = !rated && !calm
  }

  function filter(sector) {
    state.pageSector = state.pageSector === sector ? '' : sector
    render()
    if (matchMedia('(max-width:900px)').matches) $('tools').scrollIntoView()
  }
  // parts: [size, color, text]. The whole track is one unit of width.
  function bar(parts) {
    const track = el('span', 'riskTrack')
    for (const [size, tint, text] of parts) {
      if (!size) continue
      const part = el('i')
      part.style.width = 100 * size + '%'
      part.style.background = tint
      if (text) part.title = text
      track.append(part)
    }
    return track
  }
  const facts = list => list.filter(Boolean).map(text => el('span', 'riskFacts', text))
  function factionRow(id, value, track, ...lines) {
    const node = button('riskRow', () => openProfile(id), el('span', 'riskName', hex(color(id)), fullName(id)),
      el('span', 'riskValue', ...[value].flat()), track, ...facts(lines))
    node.dataset.key = id
    node.title = 'Open the profile of ' + fullName(id)
    return node
  }
  const range = () => [data.time - Number(state.hours) * 3600, data.time]
  const line = (trend, id) => spark(tools, trend, id, range(), color(id))
  const SCALE = 'Each small line starts at zero and has its own scale. A gap means that there was no complete reading.'
  const heading = text => el('h4', 'riskGroup', text)
  const note = text => el('p', 'riskNote', text)
  const empty = text => [el('p', 'lossEmpty', text)]
  const shade = (id, i) => mix(color(id), [.45, .62, .8, 1][i])
  const fleetBar = (id, list, peak) => bar(list.map((n, i) => [n / peak, shade(id, i), count(n, SIZES[i] + ' ship')]))
  const surveyed = s => s.surveyed != null ? 'Fleet survey ' + clock(s.surveyed) : s.lastSurvey != null ? 'Last fleet survey ' + clock(s.lastSurvey) : 'Awaiting fleet survey'

  const pages = {
    strength(s, {channel, sector, view}) {
      const secret = hidden()
      hint = secret ? 'Fleet positions are hidden with intelligence.' : 'Circle size shows combat ships in the last survey. Color shows who has most.'
      // Replacement rates come from deliveries and losses, so they need no survey.
      if (!s.fleet && view !== 'replacement') return s.lastSurvey == null
        ? {title: 'No fleet survey yet', lines: ['The first one takes a few minutes of game time.'], rows: []}
        : {title: 'Last fleet survey is too old', lines: ['It finished at ' + clock(s.lastSurvey) + ', more than an hour ago. Counts return with the next one.'], rows: []}
      const local = {}
      for (const [name, groups] of Object.entries(s.fleet?.sectors ?? {})) {
        const own = Object.entries(groups).filter(([id]) => !channel || id === channel).map(([id, list]) => [id, sum(list)])
        if (own.length) local[plain(name)] = {groups, own: own.sort((a, b) => b[1] - a[1]), total: sum(own.map(([, n]) => n))}
      }
      const peak = Math.max(1, ...Object.values(local).map(p => p.total))
      if (!secret) for (const [name, {own, total}] of Object.entries(local)) {
        marks.set(name, {size: total / peak, id: own[0][1] * 2 > total ? own[0][0] : 'mixed',
          text: 'about ' + count(total, 'combat ship') + (own.length > 1 ? ', most of them ' + title(own[0][0]) : ' of ' + title(own[0][0]))})
      }
      const estimate = s.fleet && 'Counted from ' + clock(s.fleet.started) + ' to ' + clock(s.fleet.finished) + '. ' +
        (s.fleet.docked ? 'Includes docked ships.' : 'Ships docked in carriers and stations are not counted.')
      const moved = s.fleet && 'Ships that moved during the survey can be missed or counted twice.'
      if (sector) {
        const here = secret ? null : local[sector]
        return {title: here ? 'About ' + count(here.total, 'combat ship') : secret ? 'Hidden' : 'No combat ships seen',
          lines: [secret ? 'Fleet positions are hidden with intelligence.' : estimate], about: [!secret && moved],
          rows: (here?.own ?? []).map(([id, n]) => factionRow(id, n.toLocaleString('en-US'), fleetBar(id, here.groups[id], here.own[0][1]), sizes(here.groups[id])))}
      }
      const all = Object.entries(s.powers).filter(([id]) => !channel || id === channel)
      if (view === 'replacement') {
        if (secret) return {title: 'Hidden', lines: ['Production and replacements are hidden with intelligence.'], rows: []}
        const late = s.since != null && s.since > data.time - Number(state.hours) * 3600 + 60
        const rows = all.filter(([, p]) => p.lost.combat || p.received.combat || p.built.ships)
          .sort(([, p], [, q]) => q.lost.combatCredits - p.lost.combatCredits || q.received.combatCredits - p.received.combatCredits)
        const lost = sum(rows.map(([, p]) => p.lost.combatCredits))
        const incomplete = rows.some(([, p]) => p.lost.combatUnpriced)
        return {title: incomplete && !lost ? 'Combat losses of unknown value' : (incomplete ? 'At least ' : '') + compact(lost) + ' of combat ships lost',
          lines: ['How much of its combat losses each faction replaced from shipyards, by value. The line marks 100%.',
            late ? 'Rates start at ' + clock(s.since) + ', when both deliveries and losses were on record.' : null],
          about: ['Values are estimates. Ships that X4 creates outside shipyards are not counted, so the real rate can be higher.',
            'Bars end at 150%. The green part is what a faction received beyond its losses.'],
          rows: rows.map(([id, p]) => {
            const made = replacement(p, s.since), track = bar(recovery(made.rate).map(([size, more]) =>
              [size, more ? '#94dbad' : color(id), more ? 'More than it lost' : 'Replaced']))
            track.className += ' goal'
            const own = p.built.credits !== p.received.credits || p.built.ships !== p.received.ships
            return factionRow(id, made.rate == null ? el('small', '', made.text) : made.text,
              made.rate == null ? null : track,
              'Lost ' + (p.lost.combat ? combatLosses(p.lost) : 'no combat ships') +
                (p.received.combat ? ', received ' + p.received.combat.toLocaleString('en-US') + ' worth ' + compact(p.received.combatCredits) : ''),
              p.built.ships || p.received.ships ? own ? 'Its shipyards built ' + compact(p.built.credits) + ' of ships of every kind. It acquired ' + compact(p.received.credits) + '.'
                : 'Its shipyards built all ' + compact(p.built.credits) + ' of the ships it acquired.' : null)
          })}
      }
      const rank = p => secret ? roughCount(ships(p)) : ships(p)
      const rows = all.filter(([, p]) => ships(p)).sort(([a, p], [b, q]) => rank(q) - rank(p) || a.localeCompare(b))
      const top = ships(rows[0]?.[1]) ?? 1
      const every = sum(rows.map(([, p]) => ships(p)))
      return {title: secret ? 'Combat ships: ' + rough(every) : 'About ' + count(every, 'combat ship'), lines: [estimate],
        about: [moved, !secret && s.fleetTrend && SCALE, secret ? 'Sizes, changes and production are hidden with intelligence.' : 'Darker parts of a bar are smaller ships. Counts say nothing about how well the ships are equipped.'],
        rows: rows.map(([id, p]) => secret ? factionRow(id, rough(ships(p)), null)
          : factionRow(id, [line(s.fleetTrend, id), ships(p).toLocaleString('en-US')], fleetBar(id, p.combat, top), sizes(p.combat), change(p, s.compared)))}
    },

    wars(s, {channel, sector}) {
      hint = 'Circle size shows the value lost in each sector. Color shows who lost more.'
      const secret = hidden()
      const wars = s.wars.filter(w => (!channel || channel in w.sides) && (!sector || w.sectors.some(n => plain(n) === sector)))
      const open = wars.find(w => warKey(w) === state.openWar)
      const places = battlefields(open ? [open] : wars), most = Math.max(1, ...[...places.values()].map(p => p.credits))
      for (const [name, {credits, by, wars: here}] of places) {
        const [first] = Object.entries(by).sort((a, b) => b[1] - a[1])
        marks.set(name, {size: Math.max(.002, credits / most), id: first?.[1] ? first[0] : 'mixed',
          text: 'fighting between ' + here.slice(0, 3).map(w => w.sides.map(title).join(' and ') + (w.credits ? ' (' + compact(w.credits) + ' lost)' : '')).join(', ') +
            (here.length > 3 ? ' and ' + count(here.length - 3, 'other pair') : '')})
      }
      const listed = channel || sector ? wars : wars.slice(0, SHOWN.wars)
      if (open && !listed.includes(open)) listed.unshift(open)
      const peak = Math.max(1, ...listed.flatMap(w => Object.values(w.sides).map(v => v.credits)))
      const rows = listed.map(war => {
        const [a, b] = inOrder(war.sides, channel), key = warKey(war)
        const table = measures({sides: {[a]: war.sides[a], [b]: war.sides[b]}}, s.powers, {since: s.since, secret})
        const half = (id, side) => {
          const fill = el('i')
          fill.style.width = 100 * war.sides[id].credits / peak + '%'
          fill.style.background = color(id)
          return el('span', 'half ' + side, fill)
        }
        const toggle = button('riskRow warRow', () => { state.openWar = state.openWar === key ? '' : key; render() },
          el('span', 'riskName', hex(color(a)), title(a), el('small', '', 'against'), hex(color(b)), title(b)),
          el('span', 'exchangeBars', el('span', '', amount(war.sides[a])), half(a, 'left'), half(b, 'right'), el('span', '', amount(war.sides[b]))),
          ...facts([standing(war, table)]))
        toggle.dataset.key = key
        toggle.setAttribute('aria-expanded', war === open)
        if (war !== open) return toggle
        const grid = el('table', 'measures', el('thead', '', el('tr', '', el('td'), ...[a, b].map(id => {
          const link = button('link', () => openProfile(id), title(id))
          link.title = 'Open the profile of ' + fullName(id)
          return el('th', '', link)
        }))), el('tbody', '', ...table.map(row => el('tr', '', el('th', '', row.label),
          ...[a, b].map((id, i) => el('td', row.ahead === id ? 'ahead' : '', row.text[i]))))))
        const attacks = secret ? [] : (data.plans ?? []).filter(p => p.phase === 'attacking' && war.sides[p.faction] && war.sides[holder(plain(p.sector))] && p.faction !== holder(plain(p.sector)))
        return el('div', 'warEntry', toggle, el('div', 'warDetail', grid,
          ...attacks.map(p => el('p', '', fullName(p.faction) + ' is invading ' + p.sector + '.')),
          war.sectors.length ? el('p', '', 'Sectors by losses: ' + war.sectors.slice(0, 5).map(name => {
            const credits = sum(war.losses?.[name] ?? [])
            return name + (credits ? ' ' + compact(credits) : '')
          }).join(', ') +
            (war.sectors.length > 5 ? ' and ' + (war.sectors.length - 5) + ' more' : '')) : null))
      })
      const rest = wars.length - listed.length
      return {title: wars.length ? count(wars.length, 'conflict') : 'No fighting recorded',
        lines: [wars.length ? 'What each side lost to the other. The longer bar is the side that lost more.' : null],
        about: ['Select a war to compare both sides on more than losses. A green figure marks the side doing better on that measure. No single one decides a war.',
          'Values are estimates at average prices. ≥ means that some losses have no known price.'],
        rows: [...rows, rest > 0 && note(count(rest, 'smaller conflict') + ' not shown. Select a faction at the top to see all of its wars.')],
        none: 'No confirmed losses between factions here in ' + span(state.hours) + '.'}
    },

    territory(s, {channel, sector}) {
      hint = 'Circles mark sectors that changed hands. Select one for its history.'
      const who = id => !id || id === 'ownerless' ? 'Unclaimed' : title(id)
      const moves = s.changes.filter(c => (!channel || [c.previous, c.current, c.holder].includes(channel)) && (!sector || plain(c.sector) === sector))
      for (const c of [...moves].reverse()) {
        marks.set(plain(c.sector), {size: .35, id: c.current === 'ownerless' ? 'mixed' : c.current,
          text: who(c.previous) + ' to ' + who(c.current) + ' at ' + clock(c.time)})
      }
      const all = Object.entries(s.powers).filter(([id, p]) => (p.sectors || p.gained || p.ceded) && (!channel || id === channel))
        .sort(([a, p], [b, q]) => q.sectors - p.sectors || a.localeCompare(b))
      const peak = Math.max(1, ...all.map(([, p]) => p.sectors))
      const changes = moves.map(c => {
        const node = button('riskRow', () => filter(plain(c.sector)), el('span', 'riskName', c.sector), el('span', 'riskValue', el('small', '', clock(c.time))),
          el('span', 'riskFacts swap', c.previous === 'ownerless' ? null : hex(color(c.previous)), who(c.previous), ' → ',
            c.current === 'ownerless' ? null : hex(color(c.current)), who(c.current)),
          ...facts([c.previous === 'ownerless' && c.holder && c.holder !== c.current && 'Last held by ' + fullName(c.holder)]))
        node.dataset.key = 'change/' + c.sector + c.time
        return node
      })
      const held = sector ? [] : all.map(([id, p]) => factionRow(id, count(p.sectors, 'sector'), bar([[p.sectors / peak, color(id)]]),
        p.gained || p.ceded ? [p.gained && 'Gained ' + p.gained, p.ceded && 'Lost ' + p.ceded].filter(Boolean).join(' · ') : null))
      return {title: moves.length ? count(moves.length, 'change') + ' of control' : 'No changes of control',
        lines: [sector ? (holder(sector) ? 'Now ' + (holder(sector) === 'ownerless' ? 'unclaimed' : 'held by ' + fullName(holder(sector))) + '.' : 'No owner reading yet.') : null],
        rows: [...(changes.length ? [heading('Changed hands'), ...changes] : []), ...(held.length ? [heading('Sectors held'), ...held] : [])],
        none: 'No changes here in ' + span(state.hours) + '.'}
    },

    economies(s, {channel, sector, rank}) {
      hint = 'Circle size shows the value of open shortages at stations in the sector.'
      const secret = hidden(), gaps = channel ? s.gapsByOwner?.[channel] ?? {} : s.gaps
      const worst = Math.max(1, ...Object.values(gaps).map(([n]) => n))
      for (const [name, [credits, stations]] of Object.entries(gaps)) {
        marks.set(plain(name), {size: credits / worst, tint: '#e7d36b', text: count(stations, 'station') + ' short of wares worth ' + compact(credits)})
      }
      const local = sector && Object.entries(gaps).find(([name]) => plain(name) === sector)?.[1]
      const all = sector ? [] : economies(s.powers, rank, secret).filter(([id]) => !channel || id === channel)
      const worth = RANKS[rank][1], peak = Math.max(1, ...all.map(([, p]) => worth(p)))
      const fleet = p => p.traders == null ? s.lastSurvey == null ? 'not surveyed' : 'no recent survey' : secret ? rough(p.traders) : p.traders.toLocaleString('en-US')
      const value = (id, p) => rank === 'traders' ? fleet(p) : rank === 'built' ? compact(p.built.credits)
        : [line(s.shortTrend, id), p.short.credits ? compact(p.short.credits) : el('small', '', 'None flagged')]
      return {title: sector ? local ? compact(local[0]) + ' short' : 'No shortages flagged' : compact(sum(all.map(([, p]) => p.short.credits))) + ' short',
        lines: [sector ? local ? count(local[1], 'station') + ' in this sector ' + (local[1] === 1 ? 'is' : 'are') + ' missing wares.' : 'GalNet News only sees stations that X4 flags as short.'
          : 'What stations are missing, at average prices, after deliveries on the way.'],
        about: [!sector && 'GalNet News only sees stations that X4 flags as short.', 'GalNet News does not read what stations produce or use, so a large shortfall can also mean a large economy.',
          rank === 'short' && !sector && s.shortTrend && SCALE],
        rows: all.map(([id, p]) => factionRow(id, value(id, p), bar([[worth(p) / peak, color(id)]]),
          p.short.stations ? count(p.short.stations, 'station') + ' short, mostly of ' + together(p.short.wares.map(([ware]) => ware)) : 'No stations flagged as short',
          'Trade and mining ships: ' + fleet(p) + (p.lost.civil ? ' · ' + p.lost.civil + ' lost' : ''),
          !secret && p.built.ships ? 'Built ' + count(p.built.ships, 'ship') + ' worth ' + compact(p.built.credits) : null))}
    },

    factions(s) {
      const secret = hidden(), {major, other} = directory({powers: s.powers, factions: data.factions, owners: data.owners ?? {}, organization: data.playerOrganization}, state.search)
      const row = id => {
        const p = s.powers[id], fleet = s.surveyed == null ? null : secret ? rough(ships(p) ?? 0) : ships(p) ? count(ships(p), 'combat ship') : 'No combat ships seen'
        const node = factionRow(id, p?.sectors ? count(p.sectors, 'sector') : '', null,
          [id === 'player' ? data.playerOrganization : FOES[s.foes[id]], fleet && (secret ? 'Combat ships: ' + fleet : fleet)].filter(Boolean).join(' · '))
        node.children[0].append(el('small', 'code', code(id)))
        return node
      }
      const found = major.length + other.length
      return {title: state.search ? found ? count(found, 'match', 'matches') : 'No match' : count(found, 'faction'),
        lines: ['Select a faction for everything GalNet News knows about it.'],
        rows: [...(major.length ? [heading('Major factions'), ...major.map(row)] : []), ...(other.length ? [heading('Smaller groups'), ...other.map(row)] : [])],
        none: 'No faction has a name or code like this.'}
    },

    supply(s, {owner, sector, view}) {
      hint = 'Circle size shows the value of the shortages listed. Select a sector to filter.'
      const filters = {...state.trade, owner, sector}, narrowed = Object.values(filters).some(Boolean)
      const found = opportunities(s, filters), {rows, wares, hostile, total} = found
      drawMenus(found, owner, sector)
      const local = new Map()
      for (const n of opportunities(s, {...filters, sector: ''}).rows) {
        const spot = local.get(plain(n.sector)) ?? local.set(plain(n.sector), {credits: 0, need: n, count: 0}).get(plain(n.sector))
        spot.credits += n.credits
        spot.count++
      }
      const worst = Math.max(1, ...[...local.values()].map(p => p.credits))
      for (const [name, {credits, need, count: n}] of local) {
        marks.set(name, {size: credits / worst, tint: '#94dbad', text: count(n, 'shortage') + ' worth ' + compact(credits) + '. ' + danger(need, s.rated)})
      }
      const rated = rows.filter(n => n.risk).length, byWare = view === 'wares' && !state.trade.ware
      const mark = n => {
        if (n.risk) return null
        const node = el('i', 'unrated', UNRATED)
        node.title = danger(n, s.rated)
        return node
      }
      const listed = rows.slice(0, SHOWN.supply), peak = (byWare ? wares : rows)[0]?.credits ?? 1
      const list = byWare ? wares.map(w => {
        const [[most]] = [...w.sectors].sort((a, b) => b[1] - a[1])
        const node = button('riskRow', () => { wareNames[w.id] = w.name; narrow({ware: w.id, search: ''}) }, el('span', 'riskName', w.name), el('span', 'riskValue', compact(w.credits)),
          bar([[w.credits / peak, '#94dbad']]), ...facts([w.units.toLocaleString('en-US') + ' units at ' + count(w.stations, 'station') + ' · most in ' + most]))
        node.dataset.key = 'ware/' + w.id
        return node
      }) : listed.map(n => {
        const node = button('riskRow', () => filter(plain(n.sector)), el('span', 'riskName', n.ware), el('span', 'riskValue', compact(n.credits)),
          el('span', 'riskFacts swap', hex(color(n.owner)), n.station + ' (' + n.code + ')'),
          el('span', 'riskFacts', n.sector, mark(n), ' · ' + n.units.toLocaleString('en-US') + ' units missing at ' + clock(n.time)), ...facts([hazard(n)]))
        node.dataset.key = n.code + '/' + n.id
        return node
      })
      if (!byWare && rows.length > listed.length) list.push(note((rows.length - listed.length) + ' smaller ones not shown. Narrow the list to see them.'))
      return {title: narrowed && total ? rows.length.toLocaleString('en-US') + ' of ' + count(total, 'open shortage') : rows.length ? count(rows.length, 'open shortage') : 'No open shortages',
        lines: ['Estimated at average prices. Check the offer before you fly.',
          !byWare && rated < rows.length ? el('span', '', el('i', 'unrated', UNRATED), s.rated ? ' Too few losses on record to rate the risk. That does not mean safe.' : ' Risk is not measured yet. That does not mean safe.') : null,
          hostile ? count(hostile, 'shortage') + ' left out at stations of factions that attack you.' : null],
        about: ['GalNet News does not read real buy offers yet. It compares each station\'s stock and incoming deliveries with its target.',
          rows.length ? (rated ? rated + ' of ' + rows.length + ' are' : 'None are') + ' in sectors with enough data for a risk rating. It compares losses there with the average for all civilian ships, and says nothing about the way there.' : null],
        rows: list, none: narrowed ? 'Nothing matches all of these filters.' : 'No station is short of wares worth 100K Cr or more.'}
    }
  }

  let data = null, revealedWar = null
  // Each page gets only its own figures. Show the last ones while newer ones load.
  const kept = {}
  function draw(next) {
    data = next
    const page = state.profile ? 'profile' : state.directory ? 'factions' : state.layer, age = data.run + '/' + data.hours
    if (data.strategy) kept[data.strategy.page] = {age, strategy: data.strategy}
    const strategy = kept[page]?.age === age && data !== demo ? kept[page].strategy : null
    const {channel, hours, pageSector: sector} = state
    // Replacement rates exist by faction only, not by sector.
    const views = page === 'strength' && sector ? [] : Object.entries(VIEWS[page] ?? {}), view = views.length ? state.views[page] : ''
    const owner = page === 'supply' ? tools.operator() : ''
    const spot = [page, state.profile, sector, view].join('|')
    const moved = spot !== place
    const drawn = [data.run, page, state.profile, hours, channel, sector, view, state.pageRank, state.openWar, hidden(), strategy, data === demo,
      page === 'supply' && [state.trade, state.menus], page === 'factions' && [state.search, data.factions, data.owners, data.playerOrganization],
      page === 'profile' && [data.factions, data.scores, data.plans, data.profile, data.profileReports, data.owners], page === 'wars' && data.plans]
    if (!changed('page', drawn)) return !!strategy
    place = spot
    marks = new Map()
    hint = ''
    const list = $('pageList'), top = list.scrollTop
    const focused = $('page').contains(document.activeElement) && document.activeElement.dataset.key
    $('pageViews').replaceChildren(...views.map(([key, label]) => {
      const node = button('', () => { state.views[page] = key; state.trade = {...state.trade, ware: ''}; render() }, label)
      node.dataset.key = 'view/' + key
      node.setAttribute('aria-pressed', key === view)
      return node
    }))
    // Hidden figures must not affect sort order, bar widths or which rows appear.
    const rank = hidden() ? 'short' : state.pageRank
    $('pageRank').hidden = page !== 'economies' || !!sector || hidden()
    $('pageRank').value = rank
    const search = $('pageSearch'), menus = page === 'supply' && !!strategy
    $('pageViews').hidden = !views.length
    search.hidden = !menus && (page !== 'factions' || data === demo)
    search.placeholder = page === 'supply' ? 'Search wares' : 'Name or code'
    search.setAttribute('aria-label', page === 'supply' ? 'Search wares' : 'Search factions by name or code')
    if (moved || document.activeElement !== search) search.value = page === 'supply' ? state.trade.search : state.search
    $('pageMenus').hidden = !menus
    $('pageMenus').setAttribute('aria-expanded', state.menus)
    $('tradeFilters').hidden = !menus || !state.menus
    $('pageControls').hidden = !views.length && $('pageRank').hidden && search.hidden
    const result = data === demo ? {title: '', lines: ['This page needs a live game.'], rows: []}
      : !strategy ? {title: '', lines: ['Waiting for data from the companion…'], rows: []}
      : page === 'profile' ? profile(state.profile, strategy, data, {...tools, bar, facts, fleetBar, range: range()})
      : pages[page](strategy, {channel, owner, sector, view, rank})
    const scope = strategy && ['strength', 'economies', 'profile', 'factions'].includes(page) ? el('div', 'riskScope', surveyed(strategy)) : ''
    $('pageSummary').replaceChildren(scope, ...(result.head ?? (result.title ? [el('h3', '', result.title)] : [])), ...result.lines.filter(Boolean).map(text => el('p', '', text)),
      about(page + view, ...(result.about ?? [])) ?? '')
    const rows = result.rows.filter(Boolean)
    list.replaceChildren(...(rows.length || !strategy || !result.none ? rows : empty(result.none)))
    list.scrollTop = moved ? 0 : top
    if (moved) $('page').scrollTop = 0
    const openedWar = page === 'wars' && rows.find(node => node.className === 'warEntry')
    if (openedWar && revealedWar !== state.openWar) openedWar.scrollIntoView({block: 'nearest'})
    revealedWar = openedWar ? state.openWar : null
    if (focused) [...$('page').querySelectorAll('[data-key]')].find(b => b.dataset.key === focused)?.focus({preventScroll: true})
    return !!strategy
  }

  return {draw, filter, ware: id => wareNames[id] ?? 'Ware', reading: sector => marks.get(sector) ?? null, key: () => [...marks], hint: () => hint || 'Waiting for data.'}
}
