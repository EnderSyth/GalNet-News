import test from 'node:test'
import assert from 'node:assert/strict'
import {campaigns, comparison, stage, invasionPanel, fronts, invasionStories, invasionSummary, notable, obstacle, readiness, remaining, scoreboard, stake, timeline, weakest} from './invasions.mjs'

const op = (over = {}) => ({faction: 'argon', sector: 'Reef', phase: 'preparing', holder: 'split', since: 1000, timed: true, deadline: null,
  force: {ships: 3, strength: 20, ready: 0, minimum: 40}, guard: [], field: null, builder: null, stake: null, steps: [], ...over})
const force = (strength, ready) => ({ships: 1, strength, ready, minimum: 40})
const attack = (ships, builder, over = {}) => op({phase: 'attacking', field: {time: 1200, ships, builders: {}, others: 0}, builder, ...over})
const none = {surveys: 2, last: null}

test('ranks plans by strength in position, not by strength assigned', () => {
  assert.equal(readiness(op({force: force(90, 0)})).stage, 'gathering')
  assert.equal(readiness(op({force: force(41, 40)})).stage, 'ready')
  assert.equal(readiness(op({force: null})), null)
  const report = {attacks: [], operations: [op({sector: 'Early', force: force(10, 0)}), op({sector: 'Assigned', force: force(200, 0)}),
    op({sector: 'Half', force: force(30, 20)}), op({sector: 'Go', force: force(50, 45)}), op({sector: 'Live', phase: 'attacking'})]}
  const s = invasionSummary(report)
  assert.deepEqual([s.attacking, s.ready, s.gathering, s.early].map(list => list.map(o => o.sector)), [['Live'], ['Go'], ['Half', 'Assigned'], ['Early']])
  assert.deepEqual(s.all.filter(notable).map(o => o.sector), ['Assigned', 'Half', 'Go', 'Live'])
  assert.equal(invasionSummary(report, {channel: 'split'}).all.length, 5, 'the holder is involved too')
  assert.equal(invasionSummary(report, {channel: 'boron'}).all.length, 0)
  assert.equal(invasionSummary(report, {sector: 'Go'}).all.length, 1)
})

test('separates meeting the threshold from launch and field intelligence', () => {
  const forceMet = op({force: force(50, 45), earliest: 1600})
  assert.equal(stage(forceMet, 1200), 'Strength met')
  assert.match(obstacle(forceMet, 1200), /Minimum preparation/)
  assert.equal(stage(forceMet, 1700), 'Awaiting launch conditions')
  assert.match(obstacle(forceMet, 1700), /delay launch/)
  assert.equal(stage(op(), 1800), 'Gathering forces')
  assert.equal(notable(op({force: force(50, null)})), false)
  assert.equal(readiness(op({force: force(null, 5)})).assigned, null)
  assert.match(obstacle(op({force: null})), /unknown/)
  const live = attack({argon: {s: 1}, teladi: {xl: 5}}, none, {guard: [{faction: 'teladi', strength: 115}]})
  assert.deepEqual(comparison(live), {attack: 20, defence: 115, ours: 1, theirs: 5, defenders: ['split', 'teladi']})
  assert.doesNotMatch(obstacle(live), /Unopposed|Outnumber/)
  assert.equal(stage(live, 1300), 'Warships in sector')
  assert.equal(stage({...live, lastFight: 1280}, 1300), 'Fighting in sector')
  assert.equal(stage({...live, holder: 'argon'}, 1300), 'Sector claimed')
  assert.equal(comparison({...live, since: 1500}).ours, null)
  assert.equal(comparison({...live, guard: [{faction: 'teladi', strength: null}]}).defence, null)
  assert.match(obstacle(attack({}, none)), /No attacking warships/)
  assert.equal(obstacle(attack({}, {surveys: 0}, {field: null})), 'Invasion underway. Waiting for updated local ship counts.')
  assert.match(obstacle(attack({}, none, {field: null})), /out of date/)
  const early = attack({}, none, {field: {time: 999, priority: true, ships: {argon: {s: 4}}}})
  assert.equal(comparison(early).ours, 4)
  assert.doesNotMatch(obstacle(early), /Waiting/)
})

test('defending factions can inspect active and historic campaigns without changing the result', () => {
  const toll = {ships: 1, stations: 0, credits: 5000, unpriced: 0}
  const first = {faction: 'argon', sector: 'Reef', holder: 'split', defenders: ['split','teladi'], launched: 10, ended: 600,
    lost: toll, destroyed: toll, defenderLost: toll, outcome: 'withdrew'}
  const report = {operations: [attack({}, none)], attacks: [first, {...first, launched: 900, ended: null, outcome: 'active'}]}
  assert.equal(invasionSummary(report, {channel: 'teladi'}).attacks.length, 2)
  assert.equal(invasionSummary(report, {channel: 'boron'}).attacks.length, 0)
  const local = invasionSummary(report, {channel: 'split', sector: 'Reef'})
  assert.equal(local.attacking.length, 1)
  const [group] = campaigns(local.attacks, {Reef: [{time: 850, previous: 'split', current: 'argon'}]}, 1050)
  assert.equal(group.end - group.first, 1040)
  assert.equal(group.lost.credits, 10000)
  assert.equal(group.defence.ships, 2)
  assert.equal(group.attempts[1].outcome, 'withdrew')
  assert.equal(group.changes[0].time, 850)
})

test('counts down and never invents a deadline', () => {
  assert.equal(remaining(attack({}, none, {deadline: 1600}), 1301), '5 min left')
  assert.equal(remaining(attack({}, none, {deadline: 1600}), 1700), 'Deadline passed')
  assert.equal(remaining(attack({}, none), 1700), 'Time left unknown')
})

test('explains what is at stake for the player', () => {
  assert.equal(stake(op()), '')
  assert.equal(stake(op({stake: {ships: 2, stations: 1, mode: 'all'}})), 'You have 2 ships and 1 station here. Argon attacks you on sight.')
  assert.match(stake(op({stake: {ships: 1, stations: 0, mode: 'none'}})), /1 ship here\. Argon does not attack you/)
  assert.match(stake(op({stake: {ships: 1, stations: 0, mode: null}})), /standing with Argon is not known/)
})

test('groups rivals and keeps unclaimed sectors apart', () => {
  const list = fronts([op(), op({faction: 'split', holder: 'argon', sector: 'Home', force: force(5, 0)}), op({faction: 'boron', holder: 'ownerless', sector: 'Free', phase: 'attacking'}),
    op({faction: 'teladi', holder: 'argon', sector: 'Home'})])
  assert.deepEqual(list.map(p => [p.key, p.mutual, p.live]), [['boron/', false, 1], ['argon/split', true, 0], ['argon/teladi', false, 0]])
  assert.deepEqual(list[1].strength, {argon: 20, split: 5})
})

test('finds the thinnest target and only among surveyed sectors', () => {
  const field = n => ({time: 1, ships: {split: {s: n}}, builders: {}})
  assert.deepEqual(weakest([op({field: field(9)}), op({sector: 'Thin', field: field(0)}), op({sector: 'Blind'})], 'split'), {sector: 'Thin', warships: 0, time: 1})
  assert.equal(weakest([op()], 'split'), null)
})

test('keeps score without counting unknown endings as failures', () => {
  const a = (outcome, ships = 0) => ({faction: 'argon', outcome, lost: {ships, stations: 0, credits: ships * 10, unpriced: 0}})
  assert.deepEqual(scoreboard([a('captured'), a('foothold', 2), a('withdrew', 1), a('unknown'), a('active')]),
    [{id: 'argon', launched: 5, active: 1, won: 2, withdrew: 1, other: 1, lost: {ships: 3, stations: 0, credits: 30, unpriced: 0}}])
})

test('tells the sector history once, newest first', () => {
  const stories = [{id: 1, time: 1500, tag: 'Construction', title: 'Station opens', location: 'Reef', channels: []},
    {id: 2, time: 1400, tag: 'Intel', title: 'Secret', location: 'Reef', channels: ['argon']}, {id: 3, time: 1450, tag: 'Battle', title: 'Elsewhere', location: 'Sol', channels: []}]
  const beats = timeline(op({steps: [{time: 1000, phase: 'preparing', reason: null, timed: false}, {time: 1600, phase: 'attacking', reason: 'ready', timed: true}]}), stories)
  assert.deepEqual(beats.map(b => b.text), ['Argon launches its attack. The force had reached launch strength.', 'Station opens', 'Argon starts preparing'])
  assert.deepEqual(invasionStories(stories, 'argon', '').map(s => s.id), [2])
  assert.deepEqual(invasionStories(stories, 'boron', '').map(s => s.id), [])
})
function panelHarness(t, data) {
  const state = {planView: 'operations', planSector: '', hours: 2}
  const nodes = {}, el = (tag, cls, ...children) => ({
    tag, cls, children: children.filter(v => v != null), dataset: {}, style: {setProperty() {}}, classList: {add() {}},
    append(...values) {this.children.push(...values)}, contains: () => false, setAttribute() {},
    querySelector(selector) {return this.children.find(c => c.tag === selector)},
    replaceChildren(...values) {this.children = values}
  })
  const $ = id => nodes[id] ??= el()
  const button = (cls, click, ...children) => ({...el('button', cls, ...children), click})
  const text = node => node?.children ? node.children.map(text).join(' ') : (node ?? '')
  let hidden = false
  const render = () => panel.draw(data)
  const panel = invasionPanel({$, el, button, hex: () => '', state, render, changed: () => true,
    storyRow: (item, {detail}) => el('button', 'row', item.title, detail),
    hidden: () => hidden, faction: () => null, openAt: () => {}, about: (key, ...texts) => el('details', 'about', ...texts)})
  globalThis.document = {activeElement: null}
  globalThis.matchMedia = () => ({matches: false})
  t.after(() => {delete globalThis.document; delete globalThis.matchMedia})
  render()
  return {panel, state, render, $, text, hide: () => {hidden = true; render()}}
}

test('strength in position reads as points, not as a number of ships', t => {
  const plan = op({sector: 'Reef', phase: 'preparing', force: {...force(210, 136), minimum: 46}})
  const {$, text} = panelHarness(t, {time: 1280, invasions: {measured: 1240, surveyed: 1200, since: 900, operations: [plan], factions: [], attacks: []}})
  assert.match(text($('planList')), /Strength 136 in position, 46 needed to launch · 210 assigned in all/)
  assert.match(text($('planSummary')), /It is not a number of ships/)
})

test('sector selection returns to the original tab and scroll position, hidden intel clears the view', t => {
  const toll = {ships: 1, stations: 0, credits: 5, unpriced: 0}
  const data = {time: 1280, invasions: {measured: 1240, surveyed: 1200, since: 900, operations: [attack({}, none)],
    factions: [], attacks: [{faction: 'argon', sector: 'Reef', outcome: 'active', launched: 1000, ended: null,
      lost: toll, destroyed: toll, defenderLost: toll}]}}
  const {panel, state, render, $, text, hide} = panelHarness(t, data)
  assert.match(text($('planList')), /Assigned strength.*Local warships/)
  for (const view of ['record', 'fronts', 'forces', 'operations']) {
    $('planViews').children.find(n => n.dataset.view === view).click()
    $('planList').scrollTop = 125
    panel.filter('Reef')
    assert.match(text($('planList')), /How it unfolded/)
    panel.filter('Reef')
    assert.equal(state.planView, view)
    assert.equal($('planList').scrollTop, 125)
  }
  assert.equal(panel.markers().length, 1)
  data.stale = true
  render()
  assert.equal(panel.markers().length, 1)
  assert.match(text($('planSummary')), /X4 is not sending data\. This is how things stood at 00:21/)
  $('planViews').children.find(n => n.dataset.view === 'record').click()
  assert.match(text($('planSummary')), /1 attack recorded/)
  data.stale = false
  hide()
  assert.equal(panel.markers().length, 0)
  assert.equal(text($('planList')), '')
})
