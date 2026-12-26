import test from 'node:test'
import assert from 'node:assert/strict'
import {empireFacts, empireReading, empireSummary, coverage, riskPanel, riskSummary, riskReading, riskStories, ratingNote, presence, times} from './risk.mjs'
import {testPage, withDocument} from './testpage.mjs'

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

test('trade risk follows the open sector, and My Empire the sector with property', t => {
  withDocument(t)
  const state = {...all, channel: 'argon', layer: 'trade', riskView: 'sector', riskSector: '', hours: '2', riskRank: 'risk'}, page = testPage(state)
  const data = {risk: {...risk, shortages: {Quiet: [['Ore', 5e6]]}, personal}, time: 39363, riskReports: [home, 'Unrelated'].map((location, id) =>
    ({id, location, title: location + ' warning', time: 39200, facts: {ships: 3}}))}
  let elsewhere = ''
  const panel = riskPanel({...page.tools, pickSector: name => { elsewhere = name }}), draw = () => panel.draw(data)
  page.render = draw
  draw()
  assert.match(page.read('riskSummary'), /1 civilian ship lost.*1× is the average risk/)
  assert.match(page.read('riskList'), /^Sector Risk per ship.*Quiet 12× 1 Xenon/)
  assert.match(page.read('riskTop'), /Quiet 12× the average risk per ship, from 3 losses since 01:00/)
  assert.match(page.read('riskRest'), /Who attacks.*Who loses ships Argon 1 Shortages within a jump Ore 5M/)
  Object.assign(state, {channel: '', riskView: 'attacker'})
  draw()
  assert.match(page.read('riskList'), /Scale Plate Pact 5 Busy's End · 5/)
  state.riskView = 'ware'
  draw()
  assert.match(page.read('riskList'), /Unidentified cargo 80 – 1.*Water 50 9 1.*Cargo is known for 1 of 10 ships/)
  state.layer = 'empire'
  draw()
  assert.match(page.read('riskSummary'), /1 loss.*4 ships.*may have changed/)
  // The most urgent sector is open.
  assert.match(page.read('riskList'), /Needs a look Heretic's End You .*Quiet/)
  assert.match(page.read('riskTop'), /You are here Heretic's End 2 ships · 1 station of yours/)
  assert.match(page.read('riskRest'), /Distance and targets are unknown.*Counts differ.*Heretic's End warning/)
  assert.doesNotMatch(page.read('riskRest'), /Unrelated/)
  assert.equal(panel.focus(), home)
  assert.equal(panel.reading('Unrelated'), null)
  panel.filter('Post')
  assert.match(page.read('riskTop'), /Post 1 ship of yours/)
  assert.match(page.read('riskRest'), /Your losses 1 loss/)
  // A sector without property has nothing here, so it opens its reports.
  panel.filter('Empty')
  assert.equal(elsewhere, 'Empty')
  panel.filter(home)
  data.stale = true
  draw()
  assert.equal(panel.reading(home).tint, '#a5b0c5')
  assert.doesNotMatch(page.read('riskList') + page.read('riskRest'), /warships? seen|4 Kha'ak warships/)
})
