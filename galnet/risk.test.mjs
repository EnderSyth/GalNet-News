import test from 'node:test'
import assert from 'node:assert/strict'
import {empireFacts, empireReading, empireSummary, coverage, riskPanel, riskSummary, riskReading, riskStories, ratingNote, presence, times} from './risk.mjs'

const group = (owner, attacker, sector, count, extra = {}) =>
  ({owner, attacker, sector, count, credits: count * 100, unpriced: 0, laden: 0, cargo: 0, ...extra})
const risk = {
  groups: [group('teladi', 'xenon', 'Quiet', 3), group('argon', 'xenon', 'Quiet', 1), group('teladi', 'scaleplate', 'Busy’s End', 5),
    group('teladi', 'khaak', 'Lone', 1, {laden: 1, cargo: 50})],
  cargo: [{owner: 'teladi', attacker: 'khaak', sector: 'Lone', ware: 'Water', ships: 1, amount: 9, credits: 50},
    {owner: 'argon', attacker: 'xenon', sector: 'Quiet', ware: null, ships: 1, amount: 0, credits: 80}],
  traffic: {ready: true, since: 3600, covered: 1800, ships: 100,
    sectors: {Quiet: {seen: 3, present: .2, rating: 12.4}, 'Busy’s End': {seen: 5, present: 40, rating: 1.5}, Lone: {seen: 1, present: 1}}}
}
const all = {channel: '', sector: '', rank: 'risk'}

test('risk ranks a deadly quiet sector above a busier one with more losses', () => {
  const byRisk = riskSummary(risk, all)
  assert.deepEqual(byRisk.sectors.map(s => s.id), ['Quiet', "Busy's End", 'Lone'])
  assert.equal(byRisk.total.count, 10)
  assert.deepEqual(riskSummary(risk, {...all, rank: 'count'}).sectors.map(s => s.id), ["Busy's End", 'Quiet', 'Lone'])
})

test('without enough traffic surveys the panel falls back to loss counts', () => {
  const early = {...risk, traffic: {...risk.traffic, ready: false, since: null, sectors: {}}}
  const summary = riskSummary(early, all)
  assert.equal(summary.byRisk, false)
  assert.equal(summary.sectors[0].id, "Busy's End")
  assert.match(ratingNote(summary.sectors[0], early.traffic), /still being measured/)
  assert.equal(presence(summary.sectors[0]), null)
})

test('faction and sector filters apply to losses, attackers and cargo, and the map keeps every sector', () => {
  const teladi = riskSummary(risk, {...all, channel: 'teladi', sector: 'Quiet'})
  assert.equal(teladi.total.count, 3)
  assert.deepEqual(teladi.attackers.map(a => [a.id, a.count]), [['xenon', 3]])
  assert.equal(teladi.sectors.length, 3)
  assert.equal(teladi.wares.length, 0)
  assert.deepEqual(riskSummary(risk, all).wares.map(w => [w.id, w.credits]), [[null, 80], ['Water', 50]])
})

test('a map reading names a main attacker only with a majority and never hides an unrated loss', () => {
  const summary = riskSummary(risk, all)
  const [quiet, , lone] = summary.sectors
  assert.deepEqual([riskReading(quiet, summary).size, riskReading(quiet, summary).id], [1, 'xenon'])
  assert.match(riskReading(quiet, summary).text, /4 civilian ships lost, mostly to Xenon, 12× the average risk/)
  assert.ok(riskReading(lone, summary).size > 0)
  const split = {...quiet, attackers: new Map([['xenon', 2], ['khaak', 2]])}
  assert.equal(riskReading(split, summary).id, 'mixed')
})

test('ratings say what they rest on', () => {
  const [quiet, , lone] = riskSummary(risk, all).sectors
  assert.equal(ratingNote(quiet, risk.traffic), '12× the average risk per ship, from 3 losses since 01:00.')
  assert.equal(ratingNote(lone, risk.traffic), 'Too few losses since 01:00 to rate.')
  assert.deepEqual([times(1.5), times(36.2)], ['1.5×', '36×'])
  assert.deepEqual([presence(quiet), presence(lone)], ['rarely any ships there', 'about 1 ship there at a time'])
})

test('warnings follow both filters, newest first', () => {
  const stories = [{id: 1, time: 5, location: 'Quiet', facts: {lossesByOwner: {teladi: {ships: 3}}}},
    {id: 2, time: 9, location: 'Busy’s End', facts: {lossesByOwner: {argon: {ships: 3}}}}]
  assert.deepEqual(riskStories(stories, '', '').map(s => s.id), [2, 1])
  assert.deepEqual(riskStories(stories, 'teladi', '').map(s => s.id), [1])
  assert.deepEqual(riskStories(stories, '', "Busy's End").map(s => s.id), [2])
})

const place = (name, extra) => ({name, owner: 'teladi', enemy: false, kills: {}, there: {}, lost: 0, credits: 0, unpriced: 0,
  losses: [], hits: [], roles: {}, ships: 0, traders: 0, stations: 0, fresh: true, observed: 39278, surveyedShips: 0, ...extra})
const home = "Heretic's End"
const personal = {time: 39363, stamp: 37658, standingsOld: true, surveyed: 39310, inventory: true, foes: {khaak: 'all', scaleplate: 'robs'}, sectors: [
  place('Lane', {kills: {scaleplate: 3}, lastTradeLoss: 38000, traders: 1, ships: 1, surveyedShips: 1}),
  place('Unrelated', {kills: {xenon: 5}}),
  place('Post', {lost: 1, credits: 1200, ships: 1, surveyedShips: 1}),
  place(home, {here: true, owner: 'ownerless', ships: 2, stations: 1, roles: {fight: 1}, surveyedShips: 1,
    there: {khaak: 4}, kills: {scaleplate: 3}})]}

test('My Empire keeps sector sightings, civilian history and personal losses separate', () => {
  const summary = empireSummary(personal)
  assert.deepEqual(summary.groups.map(([signal]) => signal), ['hostile', 'trade', 'history'])
  assert.deepEqual(summary.total, {ships: 4, stations: 1, lost: 1, credits: 1200, unpriced: 0})
  const local = empireSummary(personal, home)
  assert.equal(local.total.lost, 0)
  assert.equal(local.total.ships, 2)
  const row = local.selected[0]
  assert.match(empireFacts(row).join(' '), /4 Kha'ak warships seen at 10:54.*classified 1 ship.*Other factions lost 3 civilian ships to Scale Plate/)
  assert.equal(empireReading(row, local).tint, '#ffad66')
  assert.equal(empireSummary(personal, 'Empty').total.ships, 0)
})

test('missing intelligence and hits remain distinct, coverage measures actual minutes', () => {
  const summary = empireSummary({...personal, stamp: null, sectors: [
    place('Yard', {stations: 1, fresh: false}), place('Incident', {hits: [{time: 90}]}), place('Here', {here: true})]})
  assert.deepEqual(summary.groups.map(([key]) => key), ['hit', 'unknown'])
  assert.equal(summary.rows.length, 3)
  assert.equal(coverage({covered: 2631}, '2'), 'Traffic sampled for 43 of 120 min')
  assert.equal(coverage({covered: 0}, '8'), 'Traffic sampled for 0 of 480 min')
})

test('My Empire updates the headline and local warnings when a sector is selected', t => {
  const state = {...all, channel: 'argon', riskView: 'sector', riskSector: '', hours: '2', riskRank: 'risk'}
  const nodes = {}
  const el = (tag, cls, ...children) => ({children, dataset: {}, style: {setProperty() {}}, setAttribute() {},
    append(...items) {this.children.push(...items)}, contains: () => false,
    replaceChildren(...items) {this.children = items}})
  const $ = id => nodes[id] ??= el()
  const button = (cls, click, ...children) => ({...el('button', cls, ...children), click})
  const text = node => node?.children ? node.children.map(text).join(' ') : (node ?? '')
  const data = {risk: {...risk, personal}, time: 39363, riskReports: [home, 'Unrelated'].map((location, id) =>
    ({id, location, title: location + ' warning', time: 39200, facts: {ships: 3}}))}
  const render = () => panel.draw(data)
  const panel = riskPanel({$, el, button, state, render, changed: () => true, about: (key, ...texts) => el('details', 'about', ...texts.filter(Boolean)),
    storyRow: (item, {detail}) => el('button', 'row', item.title, detail)})
  globalThis.document = {activeElement: null}
  globalThis.matchMedia = () => ({matches: false})
  t.after(() => {delete globalThis.document; delete globalThis.matchMedia})
  render()
  // A bare 82× says nothing. The unit stands beside it, and the scale behind the info button.
  assert.match(text($('riskList')), /× {2}average risk/)
  assert.match(text($('riskSummary')), /1× is the average risk/)
  state.layer = 'empire'
  panel.draw(data)
  assert.match(text($('riskSummary')), /1 loss.*4 ships.*may have changed/)
  assert.match(text($('riskStories')), /Heretic's End warning/)
  assert.doesNotMatch(text($('riskStories')), /Unrelated/)
  assert.equal(panel.reading('Unrelated'), null)
  panel.filter(home)
  assert.match(text($('riskSummary')), /No confirmed losses.*2 ships.*1 station/)
  assert.match(text($('riskList')), /Counts differ/)
  assert.match(text($('riskList')), /Distance and targets are unknown/)
  panel.filter('Empty')
  assert.match(text($('riskSummary')), /No property recorded/)
  assert.equal($('riskHead').hidden, true)
  panel.filter('Empty')
  assert.match(text($('riskSummary')), /1 loss/)
  data.stale = true
  render()
  assert.equal(panel.reading(home).tint, '#a5b0c5')
  assert.doesNotMatch(text($('riskList')), /warships seen/)
})
