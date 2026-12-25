import test from 'node:test'
import assert from 'node:assert/strict'
import {battlefields, change, danger, directory, economies, hazard, inOrder, measures, opportunities, pagesPanel, recovery, replacement, rough, sizes, standing, title, warKey} from './pages.mjs'
import {ties} from './profile.mjs'
import {demo} from './feed.mjs'

const M = 1e6
const made = (ships = 0, credits = 0) => ({ships, credits, combat: ships, combatCredits: credits})
const power = (extra = {}) => ({received: made(), built: made(), supplied: true, sectors: 0, gained: 0, ceded: 0, traders: 0, combat: [0, 0, 0, 0], earlier: null,
  lost: {combat: 0, combatCredits: 0, combatUnpriced: 0, capitals: 0, civil: 0, civilCredits: 0, stations: 0}, short: {stations: 0, credits: 0, wares: []}, replaced: null, ...extra})
const side = (extra = {}) => ({credits: 0, unpriced: 0, ships: 0, combat: 0, combatCredits: 0, capitals: 0, stations: 0, taken: 0, ...extra})
const need = (extra = {}) => ({id: 'ore', ware: 'Ore', station: 'Smelter', code: 'AAA-1', sector: 'Reef', owner: 'teladi', units: 10, credits: 5 * M, time: 7000, risk: null, lost: 0, ...extra})

test('a missing rating reads as insufficient data, never as safe', () => {
  assert.equal(danger(need(), true), 'Insufficient risk data')
  assert.equal(danger(need({lost: 2}), true), 'Insufficient risk data · 2 civilian ships lost here')
  assert.equal(danger(need({lost: 1}), false), 'Risk not measured yet · 1 civilian ship lost here')
  assert.match(danger(need({risk: .4}), true), /the average risk$/)
  for (const text of [danger(need(), true), danger(need(), false)]) assert.doesNotMatch(text, /safe|low|no risk/i)
})

test('replacement rates need losses, deliveries and a start time', () => {
  assert.equal(replacement(power({replaced: [27, 100, 0]}), 0).text, '27%')
  assert.equal(replacement(power({replaced: [27, 100, 2]}), 0).text, 'up to 27%')
  assert.equal(replacement(power({replaced: [5000, 100, 0]}), 0).text, 'over 1,000%')
  assert.deepEqual(replacement(power({replaced: [27, 100, 0]}), null), {text: 'Not measured yet'})
  assert.deepEqual(replacement(power({supplied: false, replaced: [0, 100, 0]}), 0), {text: 'No shipyard deliveries on record'})
  assert.deepEqual(replacement(power({replaced: [27, 0, 0]}), 0), {text: 'No combat ships lost'})
  assert.deepEqual(replacement(undefined, 0), {text: 'No shipyard deliveries on record'})
})

test('unknown prices cannot give an advantage on combat losses or replacements', () => {
  const war = {sides: {argon: side({combat: 1, unpriced: 1, combatUnpriced: 1}),
    xenon: side({combat: 1, combatCredits: 100, unpriced: 1, combatUnpriced: 0})}}
  const powers = {argon: power({replaced: [90, 0, 1]}), xenon: power({replaced: [10, 100, 0]})}
  const rows = () => measures(war, powers, {since: 0})
  assert.deepEqual(rows()[3].text, ['Unpriced', '100 Cr'])
  assert.equal(rows()[4].text[0], 'Incomplete valuations')
  assert.deepEqual(rows().slice(3).map(r => r.ahead), [null, null])
  Object.assign(war.sides.argon, {combat: 2, combatCredits: 30})
  powers.argon.replaced = [90, 100, 1]
  assert.equal(rows()[4].text[0], 'up to 90%')
  assert.deepEqual(rows().slice(3).map(r => r.ahead), [null, null])
  assert.doesNotMatch(standing(war, rows()), /ahead/)
  powers.argon.replaced = [90, 100, 0]
  powers.argon.unpricedDeliveries = true
  assert.equal(rows()[4].ahead, null)
  war.sides.argon.combatUnpriced = 0
  assert.equal(rows()[3].ahead, 'argon')
})

test('a war names who is ahead on each measure and never declares a winner', () => {
  const war = {sectors: ['Reef'], sides: {argon: side({credits: 90 * M, combat: 3, combatCredits: 90 * M, capitals: 1}),
    xenon: side({credits: 100 * M, combat: 9, combatCredits: 100 * M, capitals: 4, stations: 1, taken: 1})}}
  const powers = {argon: power({replaced: [20, 100, 0]}), xenon: power({replaced: [90, 100, 0]})}
  const rows = measures(war, powers, {since: 0, secret: false})
  assert.deepEqual(rows.map(r => [r.short, r.ahead]), [['territory', 'xenon'], ['stations', 'argon'], ['capital ships', 'argon'],
    ['combat losses', null], ['replacements', 'xenon']])
  const text = standing(war, rows)
  assert.equal(text, 'Argon ahead on stations and capital ships. Xenon ahead on territory and replacements')
  assert.doesNotMatch(text, /winning|losing|won/i)
  // Production is intelligence.
  assert.equal(measures(war, powers, {since: 0, secret: true}).some(r => r.short === 'replacements'), false)
  assert.equal(measures(war, powers, {since: null, secret: false}).at(-1).ahead, null)
  assert.equal(warKey({sides: {xenon: 1, argon: 1}}), warKey(war))
  assert.equal(standing({sides: {argon: side(), xenon: side()}}, measures({sides: {argon: side(), xenon: side()}}, {}, {since: 0})), 'Nothing separates them yet')
})

test('fleet counts are compared only when the difference is clear', () => {
  assert.equal(change(power({combat: [100, 0, 0, 0], earlier: 102}), 3600), '')
  assert.match(change(power({combat: [100, 0, 0, 0], earlier: 150}), 3600), /^About 50 fewer than at 1:00|^About 50 fewer than at 01:00/)
  assert.equal(change(power({combat: [100, 0, 0, 0], earlier: null}), null), '')
  assert.equal(change(power({combat: null}), 3600), '')
  assert.equal(sizes([860, 241, 0, 64]), '64 XL · 241 M · 860 S')
  assert.deepEqual([0, 7, 14, 1175].map(rough), ['none seen', 'a few', 'about 10', 'about 1,000'])
})

test('opportunities leave out your enemies and your own stations', () => {
  const strategy = {foes: {xenon: 'all', argon: 'warships'}, needs: [need(), need({owner: 'xenon', code: 'X'}), need({owner: 'player', code: 'P'}),
    need({owner: 'argon', code: 'B', id: 'ice', ware: 'Ice', sector: 'Edge', credits: 9 * M}), need({code: 'C', sector: 'Edge', credits: M})]}
  const all = opportunities(strategy, {channel: '', sector: '', ware: ''})
  assert.deepEqual(all.rows.map(n => n.code), ['AAA-1', 'B', 'C'])
  assert.equal(all.hostile, 1)
  assert.deepEqual(all.wares.map(w => [w.id, w.credits, w.stations, w.units]), [['ice', 9 * M, 1, 10], ['ore', 6 * M, 2, 20]])
  assert.deepEqual(opportunities(strategy, {owner: 'teladi', sector: 'Edge', ware: 'ore'}).rows.map(n => n.code), ['C'])
})

test('trade filters combine, keep unrated places and count what each choice would leave', () => {
  const strategy = {foes: {xenon: 'all'}, needs: [need({units: 900}), need({code: 'B', id: 'cafe', ware: 'Café Beans', credits: 9 * M, units: 5000, sector: 'Edge', risk: 3}),
    need({code: 'C', owner: 'pioneers', credits: .2 * M, units: 7000, risk: .5}), need({code: 'X', owner: 'xenon', credits: 9 * M}), need({code: 'Y', owner: 'xenon', credits: .3 * M})]}
  const codes = filters => opportunities(strategy, filters).rows.map(n => n.code)
  assert.deepEqual(codes({credits: M}), ['AAA-1', 'B'])
  assert.deepEqual(codes({credits: M, units: 1000}), ['B'])
  assert.deepEqual(codes({search: 'cafe b'}), ['B'])
  assert.deepEqual(codes({search: 'ORE', owner: 'pioneers'}), ['C'])
  // A place without a rating is unknown, not dangerous. Only a known higher risk leaves the list.
  assert.deepEqual(codes({calm: true}), ['AAA-1', 'C'])
  const found = opportunities(strategy, {owner: 'teladi', credits: M})
  assert.deepEqual([found.total, found.hostile, found.rated], [3, 0, true])
  assert.equal(opportunities(strategy, {credits: M}).hostile, 1)
  assert.deepEqual(found.owners, {teladi: 2})
  assert.deepEqual(opportunities(strategy, {owner: 'teladi', sector: 'Edge'}).sectors, {Reef: 1, Edge: 1})
  assert.deepEqual(opportunities(strategy, {owner: 'teladi', sector: 'Edge'}).owners, {teladi: 1})
})

test('the directory finds every faction by name or code, but no label without a faction', () => {
  const known = {powers: {argon: power({sectors: 3}), khaak: power(), civilian: power(), player: power(), scaleplate: power()}, organization: 'Free Frontier',
    factions: [{id: 'argon'}, {id: 'teladi'}], owners: {Reef: 'argon', Void: 'ownerless', Edge: 'pioneers'}}
  assert.deepEqual(directory(known), {major: ['argon', 'teladi'], other: ['khaak', 'scaleplate', 'pioneers', 'player']})
  const find = query => { const {major, other} = directory(known, query); return [...major, ...other] }
  assert.deepEqual(find('khaak'), ['khaak'])
  assert.deepEqual(find("Kha'"), ['khaak'])
  assert.deepEqual(find('TEL'), ['teladi'])
  assert.deepEqual(find('segaris'), ['pioneers'])
  assert.deepEqual(find('free fr'), ['player'])
  assert.deepEqual(find('nobody at all'), [])
  // An exact code goes first.
  assert.equal(directory({...known, powers: {...known.powers, scavenger: power({sectors: 9})}}, 'sca').other[0], 'scaleplate')
})

test('economies are ranked by the chosen figure', () => {
  const powers = {argon: power({traders: 50, short: {stations: 1, credits: 5, wares: []}}), teladi: power({traders: 90, short: {stations: 1, credits: 2, wares: []}}),
    boron: power({built: made(3, 70)}), khaak: power({traders: 1}), xenon: power({traders: null})}
  assert.deepEqual(economies(powers, 'short').map(([id]) => id), ['argon', 'teladi', 'boron'])
  assert.deepEqual(economies(powers, 'traders').map(([id]) => id), ['teladi', 'argon', 'boron'])
  assert.deepEqual(economies(powers, 'built').map(([id]) => id)[0], 'boron')
})

test('relations are partial: smaller factions have none to show', () => {
  const factions = [{id: 'argon', relations: {xenon: 'W', antigone: 'A', teladi: 'N'}}, {id: 'xenon', relations: {}}, {id: 'antigone', relations: {}}, {id: 'teladi', relations: {}}]
  const bonds = Object.fromEntries(ties('argon', factions, {argon: {xenon: -30, teladi: 0}}))
  assert.deepEqual(Object.values(bonds).flat().sort(), ['Antigone', 'Teladi (0)', 'Xenon (-30)'])
  assert.equal(ties('khaak', factions, {}), null)
  assert.equal(title('argon'), 'Argon')
  assert.notEqual(title('scaleplate'), 'scaleplate')
})

// A small stand-in for the page, enough to read what a panel writes.
function harness(state) {
  const el = (tag, cls, ...children) => ({tag, className: cls ?? '', children: children.flat().filter(c => c != null), dataset: {}, style: {}, attributes: {}, setAttribute(key, value) {this.attributes[key] = value},
    scrollIntoView() {this.scrolled = true},
    append(...items) {this.children.push(...items)}, contains: () => false, querySelectorAll: () => [], replaceChildren(...items) {this.children = items}, focus() {}})
  const nodes = {}, $ = id => nodes[id] ??= el()
  const button = (cls, click, ...children) => ({...el('button', cls, ...children), click})
  const text = node => node?.children ? node.children.map(text).join(' ') : String(node ?? '')
  const all = node => node?.children ? [node, ...node.children.flatMap(all)] : []
  let secret = false, opened = null
  const draw = (tag, attributes, ...children) => Object.assign(el(tag, '', ...children), {attributes})
  const about = (key, ...texts) => el('details', 'about', ...texts.filter(Boolean))
  const panel = pagesPanel({$, el, draw, button, hex: () => el('i'), mix: c => c, changed: () => true, state, render() {}, about, storyRow: item => el('button', 'row', item.title),
    openAt() {}, openProfile: id => { opened = id }, intentions: () => [['argon', 'Preparing to invade Reef']], hidden: () => secret, holder: () => 'argon',
    pickSector() {}, openWar: key => {opened = key}, openPage: (layer, id) => {opened = layer + '/' + id},
    operator: () => state.trade.owner || state.channel, pickOperator: id => {state.trade = {...state.trade, owner: id}}})
  return {panel, state, $, nodes: id => all($(id)), read: id => text($(id)), find: (id, test) => all($(id)).find(n => n.click && test(text(n))), hide: on => { secret = on }, opened: () => opened}
}
const pageState = extra => ({channel: '', hours: '2', layer: 'strength', profile: null, pageSector: '', pageRank: 'short', openWar: '', directory: false, search: '', menus: false,
  trade: {search: '', ware: '', owner: '', credits: 0, units: 0, calm: false}, views: {strength: 'fleets', supply: 'stations'}, ...extra})
const strategy = (page, extra = {}) => ({page, since: 3600, surveyed: 7060, compared: 4060, foes: {khaak: 'all'}, standings: 7000, rated: true,
  powers: {argon: power({combat: [8, 0, 1, 0], traders: 412, built: made(4, 60 * M), received: made(5, 80 * M), replaced: [80, 100, 0], lost: {...power().lost, combat: 6, combatCredits: 100 * M}}),
    khaak: power({combat: [66, 53, 0, 0], supplied: false})}, ...extra})
const frame = s => ({run: 'r', hours: 2, time: 7200, factions: [{id: 'argon', relations: {}}], scores: {}, owners: {Reef: 'argon'}, plans: [], strategy: s})

test('a page never draws from the figures of another page', t => {
  globalThis.document = {activeElement: null}
  t.after(() => delete globalThis.document)
  const page = harness(pageState())
  assert.equal(page.panel.draw(frame(strategy('strength', {fleet: {started: 7000, finished: 7060, sectors: {Reef: {argon: [8, 0, 1, 0]}}}}))), true)
  assert.match(page.read('pageSummary'), /About 128 combat ships/)
  page.state.layer = 'wars'
  assert.equal(page.panel.draw(frame(strategy('strength', {fleet: null}))), false)
  assert.match(page.read('pageSummary'), /Waiting for data/)
  assert.equal(page.panel.draw(frame(strategy('wars', {wars: []}))), true)
  assert.match(page.read('pageList'), /No confirmed losses between factions/)
  // The demo has no figures at all.
  page.panel.draw(demo)
  assert.match(page.read('pageSummary'), /needs a live game/)
})

test('an expired survey reads as old, not as missing, and leaves the replacement rates', t => {
  globalThis.document = {activeElement: null}
  t.after(() => delete globalThis.document)
  const page = harness(pageState()), gone = {fleet: null, surveyed: null, compared: null}
  const blind = Object.fromEntries(Object.entries(strategy('strength').powers).map(([id, p]) => [id, {...p, combat: null, traders: null}]))
  page.panel.draw(frame(strategy('strength', {...gone, powers: blind, lastSurvey: null})))
  assert.match(page.read('pageSummary'), /Awaiting fleet survey.*No fleet survey yet.*The first one takes/)
  page.panel.draw(frame(strategy('strength', {...gone, powers: blind, lastSurvey: 3600})))
  assert.match(page.read('pageSummary'), /Last fleet survey 0?1:00.*Last fleet survey is too old.*finished at 0?1:00, more than an hour ago/)
  assert.doesNotMatch(page.read('pageSummary'), /first one/)
  page.state.views.strength = 'replacement'
  page.panel.draw(frame(strategy('strength', {...gone, powers: blind, lastSurvey: 3600})))
  assert.match(page.read('pageList'), /80%.*Lost 6 combat ships/)
  Object.assign(page.state, {layer: 'economies'})
  page.panel.draw(frame(strategy('economies', {...gone, powers: blind, lastSurvey: 3600, gaps: {}})))
  assert.match(page.read('pageList'), /Trade and mining ships: no recent survey/)
  page.state.profile = 'argon'
  page.panel.draw({...frame(strategy('profile', {...gone, powers: blind, lastSurvey: 3600, wars: [], changes: []})), profile: 'argon', profileReports: []})
  assert.match(page.read('pageList'), /Combat ships No survey since 0?1:00.*Trade fleet No survey since 0?1:00/)
})

test('hidden intelligence removes sizes, production and positions', t => {
  globalThis.document = {activeElement: null}
  t.after(() => delete globalThis.document)
  const page = harness(pageState()), data = frame(strategy('strength', {fleet: {started: 7000, finished: 7060, sectors: {Reef: {argon: [8, 0, 1, 0]}}}}))
  page.panel.draw(data)
  assert.match(page.read('pageList'), /1 L · 8 S/)
  assert.ok(page.panel.reading('Reef'))
  page.hide(true)
  page.panel.draw(data)
  assert.doesNotMatch(page.read('pageList'), /1 L · 8 S|\b119\b/)
  assert.match(page.read('pageList'), /a few.*about 100|about 100.*a few/)
  assert.equal(page.panel.reading('Reef'), null)
  page.state.views.strength = 'replacement'
  page.panel.draw(data)
  assert.doesNotMatch(page.read('pageSummary') + page.read('pageList'), /M Cr|%/)
  Object.assign(page.state, {layer: 'economies', pageRank: 'built'})
  page.panel.draw(frame(strategy('economies', {gaps: {}})))
  assert.doesNotMatch(page.read('pageList'), /60M Cr/)
  page.state.profile = 'argon'
  page.panel.draw({...frame(strategy('profile', {wars: [], changes: []})), profile: 'argon', profileReports: [{id: 1, title: 'Contested', tag: 'Contest'}]})
  assert.doesNotMatch(page.read('pageList'), /60M Cr|80M Cr|80%|1 L|Preparing to invade|Contested/)
  assert.match(page.read('pageList'), /Hidden with intelligence/)
})

test('a smaller faction gets a partial profile that names the gaps', t => {
  globalThis.document = {activeElement: null}
  t.after(() => delete globalThis.document)
  const page = harness(pageState({profile: 'khaak'}))
  page.panel.draw({...frame(strategy('profile', {wars: [], changes: []})), profile: 'khaak', profileReports: []})
  const text = page.read('pageList')
  assert.match(text, /About 119/)
  assert.match(text, /No shipyard deliveries on record/)
  assert.match(text, /Attacks you on sight/)
  assert.match(text, /Not available\. GalNet News reads relations between 1 major factions only/)
  assert.match(text, /Trade fleet None seen in the last survey/)
  assert.doesNotMatch(text, /Production/)
  assert.doesNotMatch(page.read('pageSummary'), /Show only news/)
  page.state.profile = 'boron'
  page.panel.draw({...frame(strategy('profile', {wars: [], changes: []})), profile: 'boron', profileReports: []})
  assert.match(page.read('pageList'), /Combat ships None seen in the last survey.*Lost No combat ships/)
})

test('replacement keeps acquired and built ships apart, and rows open profiles', t => {
  globalThis.document = {activeElement: null}
  t.after(() => delete globalThis.document)
  const page = harness(pageState({views: {strength: 'replacement', supply: 'stations'}}))
  page.panel.draw(frame(strategy('strength', {fleet: {started: 7000, finished: 7060, sectors: {}}})))
  assert.match(page.read('pageList'), /80%.*Lost 6 combat ships worth 100M Cr, received 5 worth 80M Cr.*built 60M Cr of ships of every kind\. It acquired 80M Cr/)
  page.find('pageList', text => text.includes('Argon')).click()
  assert.equal(page.opened(), 'argon')
  page.state.pageSector = 'Reef'
  page.panel.draw(frame(strategy('strength', {fleet: {started: 7000, finished: 7060, sectors: {Reef: {argon: [8, 0, 1, 0]}}}})))
  assert.equal(page.read('pageViews'), '')
  assert.match(page.read('pageSummary'), /About 9 combat ships/)
})

test('trade opportunities are labelled as estimates', t => {
  globalThis.document = {activeElement: null}
  t.after(() => delete globalThis.document)
  const page = harness(pageState({layer: 'supply'}))
  page.panel.draw(frame(strategy('supply', {gaps: {}, needs: [need(), need({code: 'B', risk: 2, sector: 'Edge'})]})))
  assert.match(page.read('pageSummary'), /Estimated at average prices\. Check the offer.*\? +Too few losses on record to rate the risk\. That does not mean safe/)
  const about = page.nodes('pageSummary').find(n => n.className === 'about')
  assert.match(about.children.join(' '), /does not read real buy offers.*1 of 2 are in sectors with enough data/)
  // The rows only carry the mark. Its reason is on the mark itself and on the map.
  assert.doesNotMatch(page.read('pageList'), /Insufficient risk data/)
  assert.deepEqual(page.nodes('pageList').filter(n => n.className === 'unrated').map(n => n.title), ['Insufficient risk data'])
  assert.match(page.read('pageList'), /2× the average risk/)
  assert.match(page.panel.reading('Reef').text, /Insufficient risk data/)
})

test('trade filters apply before the row limit and to the totals, the wares and the map', t => {
  globalThis.document = {activeElement: null}
  t.after(() => delete globalThis.document)
  const page = harness(pageState({layer: 'supply'})), data = frame(strategy('supply', {gaps: {}, needs: [
    ...Array.from({length: 70}, (_, i) => need({code: 'N' + i})), need({code: 'LAST', id: 'ice', ware: 'Ice', sector: 'Edge', credits: M, owner: 'argon'})]}))
  page.panel.draw(data)
  assert.match(page.read('pageSummary'), /71 open shortages/)
  assert.match(page.read('pageList'), /11 smaller ones not shown\. Narrow the list/)
  assert.ok(page.panel.reading('Reef'))
  page.$('pageSearch').value = ' ice '
  page.$('pageSearch').oninput()
  assert.deepEqual([page.state.trade.search, page.state.trade.ware], ['ice', ''])
  page.panel.draw(data)
  assert.match(page.read('pageSummary'), /1 of 71 open shortages/)
  assert.match(page.read('pageList'), /Ice.*LAST/)
  assert.equal(page.panel.reading('Reef'), null)
  assert.ok(page.panel.reading('Edge'))
  page.state.views.supply = 'wares'
  page.panel.draw(data)
  assert.match(page.read('pageList'), /^Ice /)
  page.find('pageList', text => text.startsWith('Ice')).click()
  assert.deepEqual([page.state.trade.search, page.state.trade.ware, page.panel.ware('ice')], ['', 'ice', 'Ice'])
  // A menu keeps a choice that no longer matches anything.
  page.state.trade = {...page.state.trade, owner: 'boron'}
  page.panel.draw(data)
  assert.match(page.read('pageList'), /Nothing matches all of these filters/)
  assert.match(page.read('tradeOwner'), /Any operator.*Argon Federation \(1\).*Queendom of Boron \(0\)/)
  assert.equal(page.$('tradeCalm').hidden, true)
})

test('the directory hides exact fleets with intelligence and opens profiles', t => {
  globalThis.document = {activeElement: null}
  t.after(() => delete globalThis.document)
  const page = harness(pageState({directory: true})), data = frame(strategy('factions'))
  page.panel.draw(data)
  assert.match(page.read('pageList'), /Major factions.*Argon Federation ARG.*9 combat ships.*Smaller groups.*Kha'ak KHK.*Attacks you on sight · 119 combat ships/)
  page.hide(true)
  page.panel.draw(data)
  assert.doesNotMatch(page.read('pageList'), /\b119\b|\b9 combat/)
  assert.match(page.read('pageList'), /Combat ships: a few.*Combat ships: about 100/)
  page.state.search = 'arg'
  page.panel.draw(data)
  assert.match(page.read('pageSummary'), /1 match/)
  page.find('pageList', text => text.includes('Argon')).click()
  assert.equal(page.opened(), 'argon')
})

test('a profile leads with four figures and opens the page behind each section', t => {
  globalThis.document = {activeElement: null}
  t.after(() => delete globalThis.document)
  const page = harness(pageState({profile: 'argon'})), short = {stations: 2, credits: 5 * M, wares: [['Ore', 5 * M]]}
  const base = strategy('profile'), powers = {...base.powers, argon: {...base.powers.argon, short, gained: 1}}
  const lines = {fleetTrend: {times: [0, 3600, 7060], values: {argon: [12, null, 9]}}, shortTrend: {times: [3600, 7200], values: {argon: [M, 5 * M]}}}
  const data = {...frame({...base, powers, ...lines, wars: [], changes: []}), profile: 'argon', profileReports: []}
  page.panel.draw(data)
  assert.match(page.read('pageSummary'), /Sectors 1.*Gained 1.*Combat fleet 9.*Shortages 5M Cr.*At 2 stations.*Fighting Nobody/)
  assert.equal(page.nodes('pageSummary').filter(n => n.className === 'spark').length, 2)
  assert.equal(page.nodes('pageList').filter(n => n.className === 'plot').length, 2)
  for (const [text, target] of [['what its stations need', 'supply/argon'], ['fleets on the map', 'strength/argon'], ['losses by sector', 'losses/argon']]) {
    page.find('pageList', t => t.includes(text)).click()
    assert.equal(page.opened(), target)
  }
  page.hide(true)
  page.panel.draw(data)
  assert.equal(page.nodes('pageSummary').filter(n => n.className === 'spark').length, 1)
  assert.equal(page.nodes('pageList').filter(n => n.className === 'plot').length, 1)
  assert.doesNotMatch(page.read('pageList'), /fleets on the map|1 L · 8 S/)
  // Nobody can sell to a faction that shoots on sight.
  page.hide(false)
  page.panel.draw({...data, strategy: {...data.strategy, foes: {argon: 'all'}}})
  assert.equal(page.find('pageList', t => t.includes('what its stations need')), undefined)
})

test('lines appear beside current totals only', t => {
  globalThis.document = {activeElement: null}
  t.after(() => delete globalThis.document)
  const trend = {times: [3600, 7200], values: {argon: [8, 9]}}
  const page = harness(pageState()), sparks = () => page.nodes('pageList').filter(n => n.className === 'spark').length
  page.panel.draw(frame(strategy('strength', {fleetTrend: trend, fleet: {started: 7000, finished: 7060, sectors: {}, docked: true}})))
  assert.equal(sparks(), 1)
  assert.match(page.read('pageSummary'), /starts at zero and has its own scale/)
  page.hide(true)
  page.panel.draw(frame(strategy('strength', {fleetTrend: trend, fleet: {started: 7000, finished: 7060, sectors: {}, docked: true}})))
  assert.equal(sparks(), 0)
  page.hide(false)
  Object.assign(page.state, {layer: 'economies', pageRank: 'traders'})
  page.panel.draw(frame(strategy('economies', {gaps: {}, shortTrend: trend})))
  assert.equal(sparks(), 0)
  page.state.pageRank = 'short'
  page.panel.draw(frame(strategy('economies', {gaps: {}, shortTrend: trend})))
  assert.equal(sparks(), 1)
})

test('a profile link opens and reveals a conflict below the first twenty', t => {
  globalThis.document = {activeElement: null}
  t.after(() => delete globalThis.document)
  const wars = Array.from({length: 20}, (_, i) => ({sides: {xenon: side({credits: M}), ['other' + i]: side()}, sectors: ['Edge']}))
  wars.push({sides: {argon: side({credits: 1}), holyorder: side()}, sectors: ['Reef']})
  const page = harness(pageState({profile: 'argon'}))
  page.panel.draw(frame(strategy('profile', {wars, changes: []})))
  page.find('pageList', text => text.includes('Holy Order')).click()
  assert.equal(page.opened(), 'argon+holyorder')
  Object.assign(page.state, {profile: null, layer: 'wars', openWar: page.opened()})
  const data = frame(strategy('wars', {wars}))
  page.panel.draw(data)
  assert.match(page.read('pageList'), /Argon against\s+Holy Order/)
  assert.match(page.read('pageList'), /Capital warships lost/)
  assert.ok(page.nodes('pageList').find(n => n.className === 'warEntry')?.scrolled)
  assert.match(page.panel.reading('Reef').text, /Argon and Holy Order/)
  page.panel.draw(data)
  assert.ok(!page.nodes('pageList').find(n => n.className === 'warEntry')?.scrolled)
})

test('war map and sector filter include sectors outside the five named in the detail', t => {
  globalThis.document = {activeElement: null}
  t.after(() => delete globalThis.document)
  const page = harness(pageState({layer: 'wars', openWar: 'argon+xenon'}))
  const wars = [{sides: {argon: side(), xenon: side()}, sectors: ['A', 'B', 'C', 'D', 'E', 'Reef']}]
  const data = frame(strategy('wars', {wars}))
  page.panel.draw(data)
  assert.ok(page.panel.reading('Reef'))
  page.state.pageSector = 'Reef'
  page.panel.draw(data)
  assert.match(page.read('pageSummary'), /1 conflict/)
  assert.match(page.read('pageList'), /A, B, C, D, E and 1 more/)
})

test('economy markers, scale and selected sector use the station owner filter', t => {
  globalThis.document = {activeElement: null}
  t.after(() => delete globalThis.document)
  const page = harness(pageState({layer: 'economies', channel: 'argon'}))
  const data = frame(strategy('economies', {gaps: {Reef: [8 * M, 3], Edge: [10 * M, 1]}, gapsByOwner: {argon: {Reef: [M, 1]}}}))
  page.panel.draw(data)
  assert.equal(page.panel.reading('Reef').size, 1)
  assert.match(page.panel.reading('Reef').text, /1 station short of wares worth 1M Cr/)
  assert.equal(page.panel.reading('Edge'), null)
  page.state.pageSector = 'Reef'
  page.panel.draw(data)
  assert.match(page.read('pageSummary'), /1M Cr short/)
  page.state.channel = 'boron'
  page.panel.draw(data)
  assert.match(page.read('pageSummary'), /No shortages flagged/)
  page.state.channel = ''
  page.panel.draw(data)
  assert.match(page.read('pageSummary'), /8M Cr short/)
  assert.equal(page.panel.reading('Reef').size, .8)
})

test('hiding intelligence disables production and fleet ranking, even for a previously selected sort', t => {
  globalThis.document = {activeElement: null}
  t.after(() => delete globalThis.document)
  const page = harness(pageState({layer: 'economies'}))
  const powers = {
    boron: power({traders: 119, built: made(5, 5 * M), short: {stations: 1, credits: M, wares: []}}),
    argon: power({traders: 111, built: made(2, M), short: {stations: 1, credits: 2 * M, wares: []}}),
    xenon: power({built: made(6, 9 * M)})}
  const data = frame(strategy('economies', {powers, gaps: {}}))
  const order = () => page.nodes('pageList').filter(n => n.dataset.key).map(n => n.dataset.key)
  for (const rank of ['built', 'traders']) {
    page.state.pageRank = rank
    page.hide(true)
    page.panel.draw(data)
    assert.equal(page.$('pageRank').hidden, true)
    assert.deepEqual(order(), ['argon', 'boron'])
    assert.deepEqual(page.nodes('pageList').map(n => n.style.width).filter(Boolean), ['100%', '50%'])
    assert.doesNotMatch(page.read('pageList'), /111|119|Built|Hidden|Xenon/)
    page.hide(false)
    page.panel.draw(data)
    assert.equal(page.$('pageRank').hidden, false)
    assert.equal(order()[0], rank === 'built' ? 'xenon' : 'boron')
  }
})

test('war circles compare each sector by its own losses, over every war fought there', () => {
  const wars = [{sides: {holyorder: side(), paranid: side()}, sectors: ['Claim', 'Vision'], losses: {Claim: [60 * M, 130 * M], Vision: [2 * M, 0]}},
    {sides: {paranid: side(), xenon: side()}, sectors: ['Vision', 'Edge'], losses: {Vision: [0, 5 * M]}}]
  const places = battlefields(wars)
  assert.deepEqual([...places].map(([name, p]) => [name, p.credits / M]), [['Claim', 190], ['Vision', 7], ['Edge', 0]])
  assert.deepEqual(places.get('Vision').wars.map(w => w.sides[1]), ['xenon', 'paranid'])
  assert.equal(places.get('Vision').by.xenon, 5 * M)
})

test('a war lists the faction you follow first, otherwise the side that lost more', () => {
  const sides = {holyorder: side({credits: 110 * M}), paranid: side({credits: 290 * M})}
  assert.deepEqual(inOrder(sides, ''), ['paranid', 'holyorder'])
  assert.deepEqual(inOrder(sides, 'holyorder'), ['holyorder', 'paranid'])
  assert.deepEqual(inOrder(sides, 'xenon'), ['paranid', 'holyorder'])
  assert.equal(hazard(need()), '')
  assert.equal(hazard(need({risk: 82, lost: 2})), '82× the average risk · 2 civilian ships lost here')
})

test('replacement bars keep a surplus apart from break-even', () => {
  const [full, more] = recovery(1.32), [even, none] = recovery(1)
  assert.equal(full[0], even[0])
  assert.ok(more[0] > 0 && none[0] === 0)
  assert.ok(recovery(20).reduce((n, [size]) => n + size, 0) <= 1 + 1e-9)
  assert.deepEqual(recovery(null), [])
})
