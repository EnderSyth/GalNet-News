// Everything GalNet News knows about one faction, with a plain note wherever it knows nothing.
import {blocs, clock, color, compact, fullName, plain, relations, span, withoutIntel} from './feed.mjs'
import {change, combatLosses, count, measures, replacement, rough, ships, sizes, standing, title, warKey} from './pages.mjs'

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

export function profile(id, s, data, tools) {
  const {el, button, hex, hidden, fleetBar, surveyed, storyRow, openAt, openWar, openPage, pickSector, intentions, link, links, section, facts, rows, twin, fleetTrend, shortTrend, small} = tools
  const power = s.powers[id], secret = hidden(), major = Object.hasOwn(blocs, id)
  const more = (text, layer) => link(text, () => openPage(layer, id), 'more/' + layer)

  const held = Object.entries(data.owners ?? {}).filter(([, owner]) => owner === id).map(([name]) => plain(name)).sort()
  const total = ships(power), lost = power?.lost, short = power?.short
  const wars = s.wars.filter(w => id in w.sides), foe = war => Object.keys(war.sides).find(f => f !== id)
  const moves = s.changes.filter(c => c.previous === id || c.current === id)
  const trend = secret || !total || s.compared == null ? '' : change(power, s.compared)
  const unseen = s.lastSurvey == null ? 'No survey yet' : 'No survey since ' + clock(s.lastSurvey)
  const price = side => side.credits ? (side.unpriced ? '≥ ' : '') + compact(side.credits).replace(' Cr', '') : side.ships || side.stations ? 'Unpriced' : '0'
  const sections = {}
  const part = (key, name, ...body) => sections[key] = section(name, ...body)
  // Each figure leads to the section that explains it.
  const vital = (key, label, value, detail, line) => {
    const node = button('vital', () => sections[key].scrollIntoView({block: 'nearest'}),
      el('span', 'label', label), el('span', 'figure', value, line), detail ? el('span', 'detail', detail) : null)
    node.dataset.key = 'vital/' + key
    return node
  }

  const parts = []
  if (wars.length) {
    const listed = wars.slice(0, 6), peak = Math.max(1, ...listed.flatMap(w => Object.values(w.sides).map(v => v.credits)))
    parts.push(part('wars', ['Wars', el('small', '', 'Destroyed and lost, Cr')], rows(listed.map(war => {
      const other = foe(war), node = button('who', () => openWar(warKey(war)), hex(color(other)), el('span', '', fullName(other)))
      node.dataset.key = 'war/' + warKey(war)
      node.title = standing(war, measures(war, s.powers, {since: s.since, secret}))
      return twin(node, peak, [war.sides[other].credits, color(id), price(war.sides[other])], [war.sides[id].credits, color(other), price(war.sides[id])])
    })), wars.length > 6 && (major ? links(more('Show all ' + wars.length + ' conflicts', 'wars')) : el('p', 'fine', count(wars.length - 6, 'smaller conflict') + ' not shown.'))))
  }

  const made = replacement(power, s.since)
  parts.push(part('military', 'Military', ...(secret || !total ? [] : fleetTrend()), secret || !total ? null : fleetBar(id, power.combat, total), facts([
      ['Combat ships', s.surveyed == null ? unseen : !total ? 'None seen in the last survey' : secret ? capital(rough(total))
        : 'About ' + total.toLocaleString('en-US') + ' · ' + sizes(power.combat)],
      ['Trend', trend || (secret || !total || s.compared == null ? '' : 'Little change since ' + clock(s.compared))],
      ['Lost', lost?.combat ? combatLosses(lost) + (lost.capitals ? ', including ' + count(lost.capitals, 'capital ship') : '') : 'No combat ships'],
      ['Stations lost', lost?.stations ? String(lost.stations) : ''],
      ...(secret ? [['Production', 'Hidden with intelligence']] : [
        ['Replaced', made.rate == null ? made.text : made.text + ' of its combat losses by value'],
        ['Acquired', power?.received.ships ? count(power.received.ships, 'ship') + ' worth ' + compact(power.received.credits) + ' from shipyards' : ''],
        ['Built', power?.built.ships ? count(power.built.ships, 'ship') + ' worth ' + compact(power.built.credits) + ' at its own shipyards' : '']])]),
    links(major && total && !secret && more('Its fleets on the map', 'strength'), (lost?.combat || lost?.civil || lost?.stations) && more('Its losses by sector', 'losses'))))

  const goals = secret ? [] : intentions(id)
  if (goals.length) parts.push(part('plans', 'Invasions', ...goals.map(([faction, text]) => el('p', 'goal', hex(color(faction)), text)), major && links(more('Its invasion plans', 'plans'))))

  parts.push(part('territory', 'Territory', facts([
      ['Holds', held.length ? count(held.length, 'sector') : 'No sectors'],
      ...moves.slice(0, 6).map(c => [clock(c.time), (c.current === id ? 'Gained ' : 'Lost ') + c.sector +
        (c.current === id ? c.previous === 'ownerless' ? ', which was unclaimed' : ' from ' + fullName(c.previous)
          : c.current === 'ownerless' ? ', now unclaimed' : ' to ' + fullName(c.current))])]),
    held.length ? el('p', 'names', ...held.map(name => link(name, () => pickSector(name), 'land/' + name))) : null,
    major && moves.length ? links(more('The changes on the map', 'territory')) : null))

  const sells = short?.stations && id !== 'player' && s.foes[id] !== 'all'
  parts.push(part('economy', 'Economy', ...shortTrend(), facts([
      ['Short of', short?.stations ? short.wares.map(([ware, credits]) => ware + ' ' + compact(credits)).join(', ') : 'Nothing flagged by X4'],
      ['Shortfall', short?.stations ? compact(short.credits) + ' at ' + count(short.stations, 'station') + ', at average prices' : ''],
      ['Trade fleet', s.surveyed == null ? unseen : !power?.traders ? 'None seen in the last survey' : secret ? capital(rough(power.traders)) : 'About ' + count(power.traders, 'trade and mining ship')],
      ['Traders lost', lost?.civil ? count(lost.civil, 'civilian ship') + ' worth ' + compact(lost.civilCredits) : '']]),
    links(sells && more('What its stations need', 'supply'), major && !secret && more('Its factories', 'economies'), major && !secret && more('Its trade balance', 'balance'))))

  const bonds = ties(id, data.factions, data.scores)
  const toward = id === 'player' ? '' : s.standings == null ? 'Unknown until GalNet News reads a save' : FOES[s.foes[id]] ?? 'Not hostile to you'
  parts.push(part('relations', 'Relations', facts([
      id !== 'player' && ['Toward you', toward + (s.standings == null ? '' : ' · save from ' + clock(s.standings))],
      ...(bonds ?? []).map(([state, names]) => [relations[state], names.join(', ')]),
      !bonds && ['With others', 'Not available. GalNet News reads relations between ' + data.factions.length + ' major factions only.']]),
    major ? links(more('Compare relations', 'relations')) : null))

  const news = data.profile === id ? secret ? withoutIntel((data.profileReports ?? []).filter(i => i.tag !== 'Contest')) : data.profileReports ?? [] : null
  const latest = section('Latest news', news?.length ? el('div', 'stories', ...news.slice(0, 8).map(item => {
      const node = storyRow(item, {action: () => openAt(plain(item.location), item.id)})
      node.dataset.key = 'news/' + item.id
      return node
    })) : el('p', 'text', news ? 'None in ' + span(data.hours) + '.' : 'Loading…'), major && news?.length ? links(more('Only news about them', 'reports')) : null)
  return {scope: surveyed, title: el('h2', 'profileName', hex(color(id)), fullName(id)), rest: [latest], body: [el('div', 'sheet', ...parts)],
    extra: [el('div', 'vitals',
      vital('territory', 'Sectors', held.length ? String(held.length) : 'None', [power?.gained && 'Gained ' + power.gained, power?.ceded && 'Lost ' + power.ceded].filter(Boolean).join(' · ')),
      vital('military', 'Combat fleet', s.surveyed == null ? 'Unknown' : !total ? 'None seen' : secret ? capital(rough(total)) : total.toLocaleString('en-US'), s.surveyed == null ? unseen : trend, secret || !total ? null : small(s.fleetTrend)),
      vital('economy', 'Shortages', short?.stations ? compact(short.credits) : 'None', short?.stations ? 'At ' + count(short.stations, 'station') : 'Nothing flagged by X4', small(s.shortTrend)),
      vital(wars.length ? 'wars' : 'military', 'Fighting', wars.length ? count(wars.length, 'faction') : 'Nobody', wars.length ? wars.slice(0, 2).map(w => title(foe(w))).join(', ') + (wars.length > 2 ? ' and others' : '') : 'In ' + span(data.hours)))]}
}
