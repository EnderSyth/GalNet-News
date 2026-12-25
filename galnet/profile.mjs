// Everything GalNet News knows about one faction, with a plain note wherever it knows nothing.
import {amount, blocs, clock, color, compact, fullName, plain, relations, span, withoutIntel} from './feed.mjs'
import {change, combatLosses, count, measures, replacement, rough, ships, sizes, standing, title, warKey} from './pages.mjs'
import {chart, points, known, spark} from './trend.mjs'

export const FOES = {all: 'Attacks you on sight', warships: 'Attacks your combat ships', robs: 'Robs traders'}

const capital = text => text[0].toUpperCase() + text.slice(1)

// The bridge reads relations between nine factions. For the rest, the wars on record are all there is.
export function ties(id, factions, scores) {
  const own = factions.find(f => f.id === id)
  if (!own) return null
  const score = other => scores?.[id]?.[other]
  return Object.keys(relations).map(state => [state, factions.filter(f => f.id !== id && own.relations[f.id] === state)
    .sort((a, b) => Math.abs(score(b.id) ?? 0) - Math.abs(score(a.id) ?? 0) || a.id.localeCompare(b.id))
    .map(f => title(f.id) + (Number.isInteger(score(f.id)) ? ' (' + score(f.id) + ')' : ''))]).filter(([, names]) => names.length)
}

// The sections a reader opened stay open from one faction to the next.
const open = new Set(['wars', 'news'])

export function profile(id, s, data, tools) {
  const {el, button, hex, hidden, facts, fleetBar, storyRow, openAt, openWar, openPage, pickSector, intentions, range} = tools
  const power = s.powers[id], secret = hidden(), major = Object.hasOwn(blocs, id)
  const line = (label, ...value) => value.some(Boolean) ? [el('dt', '', label), el('dd', '', ...value)] : []
  const list = (...lines) => el('dl', 'riskDetail', ...lines.flat())
  const more = (text, layer) => el('p', 'riskNote', button('link', () => openPage(layer, id), text))
  // A closed section still says the most important thing about its subject.
  const sections = {}
  function section(key, name, gist, ...body) {
    const summary = el('summary', '', el('span', '', name), el('span', 'gist', gist ?? ''))
    summary.dataset.key = 'section/' + key
    const node = el('details', 'section', summary, ...body.filter(Boolean))
    node.open = open.has(key)
    node.ontoggle = () => node.open ? open.add(key) : open.delete(key)
    return sections[key] = node
  }

  const held = Object.entries(data.owners ?? {}).filter(([, owner]) => owner === id).map(([name]) => plain(name)).sort()
  const total = ships(power), lost = power?.lost, short = power?.short
  const wars = s.wars.filter(w => id in w.sides), foe = war => Object.keys(war.sides).find(f => f !== id)
  const moves = s.changes.filter(c => c.previous === id || c.current === id)
  const trend = secret || !total || s.compared == null ? '' : change(power, s.compared)
  const unseen = s.lastSurvey == null ? 'No survey yet' : 'No survey since ' + clock(s.lastSurvey)
  const worth = side => amount(side) === 'None' ? 'nothing' : amount(side)
  // Each figure opens the section that explains it.
  const vital = (key, label, value, detail, trend) => {
    const node = button('vital', () => {
      sections[key].open = true
      sections[key].scrollIntoView({block: 'nearest'})
    }, el('span', 'label', label), el('span', 'figure', value, trend), detail ? el('span', 'detail', detail) : null)
    node.dataset.key = 'vital/' + key
    return node
  }
  const small = (trend, hide) => hide ? null : spark(tools, trend, id, range, color(id))
  const head = [el('h3', 'profileName', hex(color(id)), fullName(id)), el('div', 'vitals',
    vital('territory', 'Sectors', held.length ? String(held.length) : 'None', [power?.gained && 'Gained ' + power.gained, power?.ceded && 'Lost ' + power.ceded].filter(Boolean).join(' · ')),
    vital('military', 'Combat fleet', s.surveyed == null ? 'Unknown' : !total ? 'None seen' : secret ? capital(rough(total)) : total.toLocaleString('en-US'), s.surveyed == null ? unseen : trend, small(s.fleetTrend, secret || !total)),
    vital('economy', 'Shortages', short?.stations ? compact(short.credits) : 'None', short?.stations ? 'At ' + count(short.stations, 'station') : 'Nothing flagged by X4', small(s.shortTrend)),
    vital(wars.length ? 'wars' : 'military', 'Fighting', wars.length ? count(wars.length, 'faction') : 'Nobody', wars.length ? wars.slice(0, 2).map(w => title(foe(w))).join(', ') + (wars.length > 2 ? ' and others' : '') : 'In ' + span(data.hours)))]

  const rows = []
  if (wars.length) rows.push(section('wars', 'Wars', '', ...wars.slice(0, 5).map(war => {
    const other = foe(war)
    const node = button('riskRow', () => openWar(warKey(war)), el('span', 'riskName', hex(color(other)), fullName(other)),
      el('span', 'riskValue', el('small', '', 'lost ' + worth(war.sides[id]) + ' · destroyed ' + worth(war.sides[other]))),
      ...facts([standing(war, measures(war, s.powers, {since: s.since, secret}))]))
    node.dataset.key = 'war/' + warKey(war)
    node.title = 'Compare the two sides'
    return node
  }), wars.length > 5 && (major ? more('Show all ' + wars.length + ' conflicts', 'wars')
    : el('p', 'riskNote', count(wars.length - 5, 'smaller conflict') + ' not shown.'))))

  // Say where the line begins when it does not cover the whole range.
  function graph(trend, options) {
    const first = known(points(trend, id))[0]?.[0], node = chart(tools, {trend, id, range, tint: color(id), ...options})
    return node && first > range[0] + 900 ? [node, el('p', 'riskNote', 'Comparable readings start at ' + clock(first) + '.')] : [node]
  }
  const made = replacement(power, s.since)
  rows.push(section('military', 'Military', lost?.combat ? 'Lost ' + count(lost.combat, 'combat ship') : 'No losses',
    ...(secret || !total ? [] : graph(s.fleetTrend, {name: 'Combat ships', format: n => Math.round(n).toLocaleString('en-US'), missing: 'No comparable survey'})),
    secret || !total ? null : el('div', 'riskRow', fleetBar(id, power.combat, total)), list(
      line('Combat ships', s.surveyed == null ? unseen : !total ? 'None seen in the last survey' : secret ? capital(rough(total))
        : 'About ' + total.toLocaleString('en-US') + ' · ' + sizes(power.combat)),
      line('Trend', trend || (secret || !total || s.compared == null ? '' : 'Little change since ' + clock(s.compared))),
      line('Lost', lost?.combat ? combatLosses(lost) + (lost.capitals ? ', including ' + count(lost.capitals, 'capital ship') : '') : 'No combat ships'),
      line('Stations lost', lost?.stations ? String(lost.stations) : ''),
      ...(secret ? [line('Production', 'Hidden with intelligence')] : [
        line('Replaced', made.rate == null ? made.text : made.text + ' of its combat losses by value'),
        line('Acquired', power?.received.ships ? count(power.received.ships, 'ship') + ' worth ' + compact(power.received.credits) + ' from shipyards' : ''),
        line('Built', power?.built.ships ? count(power.built.ships, 'ship') + ' worth ' + compact(power.built.credits) + ' at its own shipyards' : '')])),
    major && total && !secret && more('Show its fleets on the map', 'strength'),
    lost?.combat || lost?.civil || lost?.stations ? more('Show its losses by sector', 'losses') : null))

  const goals = secret ? [] : intentions(id)
  if (goals.length) rows.push(section('plans', 'Invasions', goals[0][1], ...goals.map(([faction, text]) => el('p', 'riskNote goal', hex(color(faction)), text)),
    major && more('Show its invasion plans', 'plans')))

  rows.push(section('territory', 'Territory', moves.length ? (moves[0].current === id ? 'Gained ' : 'Lost ') + moves[0].sector : 'No changes', list(
    line('Holds', held.length ? count(held.length, 'sector') : 'No sectors'),
    moves.slice(0, 6).map(c => line(clock(c.time), (c.current === id ? 'Gained ' : 'Lost ') + c.sector +
      (c.current === id ? c.previous === 'ownerless' ? ', which was unclaimed' : ' from ' + fullName(c.previous)
        : c.current === 'ownerless' ? ', now unclaimed' : ' to ' + fullName(c.current)))).flat()),
    held.length ? el('div', 'riskNote sectorList', ...held.map(name => button('link', () => pickSector(name), name))) : null,
    major && moves.length ? more('Show the changes on the map', 'territory') : null))

  const sells = short?.stations && id !== 'player' && s.foes[id] !== 'all'
  rows.push(section('economy', 'Economy', short?.stations ? 'Short of ' + short.wares[0][0] : 'No shortages flagged',
    ...graph(s.shortTrend, {name: 'Value of shortages', format: n => n ? compact(n) : 'None', missing: 'No complete reading'}), list(
    line('Short of', short?.stations ? short.wares.map(([ware, credits]) => ware + ' ' + compact(credits)).join(', ') : 'Nothing flagged by X4'),
    line('Shortfall', short?.stations ? compact(short.credits) + ' at ' + count(short.stations, 'station') + ', at average prices' : ''),
    line('Trade fleet', s.surveyed == null ? unseen : !power?.traders ? 'None seen in the last survey' : secret ? capital(rough(power.traders)) : 'About ' + count(power.traders, 'trade and mining ship')),
    line('Traders lost', lost?.civil ? count(lost.civil, 'civilian ship') + ' worth ' + compact(lost.civilCredits) : '')),
    sells ? more('Show what its stations need', 'supply') : null,
    major && short?.stations ? more('Show its shortages by sector', 'economies') : null))

  const bonds = ties(id, data.factions, data.scores)
  const toward = id === 'player' ? '' : s.standings == null ? 'Unknown until GalNet News reads a save' : FOES[s.foes[id]] ?? 'Not hostile to you'
  rows.push(section('relations', 'Relations', s.standings == null ? '' : toward, list(
    ...(id === 'player' ? [] : [line('Toward you', toward + (s.standings == null ? '' : ' · save from ' + clock(s.standings)))]),
    ...(bonds ?? []).map(([state, names]) => line(relations[state], names.join(', '))),
    bonds ? [] : line('With others', 'Not available. GalNet News reads relations between ' + data.factions.length + ' major factions only.'))))

  const news = data.profile === id ? secret ? withoutIntel((data.profileReports ?? []).filter(i => i.tag !== 'Contest')) : data.profileReports ?? [] : null
  rows.push(section('news', 'Latest news', news?.length ? '' : news ? 'None in ' + span(data.hours) : 'Loading…', ...(news ?? []).slice(0, 8).map(item => {
    const node = storyRow(item, {action: () => openAt(plain(item.location), item.id)})
    node.dataset.key = 'news/' + item.id
    return node
  }), major && news?.length ? more('Show only news about them', 'reports') : null))
  return {head, lines: [], rows}
}
