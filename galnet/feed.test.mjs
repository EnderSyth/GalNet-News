import test from 'node:test'
import assert from 'node:assert/strict'
import {amount, waiting, waitingFor, edition, validFrame, articleNote, exactFigures, blocs, color, compact, lossSummary, lossStories, lossSegments, campaignStats, involved,
  figure, sectorsOf, nearbyReports, stance, relationSummary, worth, kind, storyColor, footing, footingSummary, belligerents, withoutIntel, performanceNote, coverage, sectorTally} from './feed.mjs'

test('a profile sector without map coordinates skips distance sorting', () => {
  const map = new Map([['Home', [0, 0]], ['Close', [1, 0]], ['Far', [5, 0]]])
  const news = [{location: 'Far'}, {location: 'Modded sector'}, {location: 'Close'}]
  assert.equal(nearbyReports(news, 'Modded sector', map), null)
  assert.equal(nearbyReports(news, 'Home', undefined), null)
  assert.deepEqual(nearbyReports(news, 'Home', map), [news[2], news[0]])
})

const luminance = hex => hex.match(/[a-f\d]{2}/gi).reduce((sum, part, i) => {
  const v = parseInt(part, 16) / 255
  return sum + (v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4) * [.2126, .7152, .0722][i]
}, 0)

test('each visible story type has a distinct, readable accent even on the selected row', () => {
  const items = ['Contest', 'War', 'Battle', 'Losses', 'Intel', 'Capture', 'Trade', 'Shipping', 'Shortage',
    'Territory', 'Diplomacy', 'Defence', 'Construction', 'Briefing', 'Dispatch', 'Breaking', 'Insurance'].map(tag => ({tag}))
  items.push({tag: 'Losses', facts: {stations: 1}}, {tag: 'Trade', facts: {ships: 1}})
  const colors = items.map(storyColor)
  assert.equal(new Set(colors).size, items.length)
  assert.equal(storyColor({tag: 'Tension'}), storyColor({tag: 'Diplomacy'}))
  assert.equal(storyColor({tag: 'Contest', channels: ['argon']}), storyColor({tag: 'Contest', channels: ['boron']}))
  for (const color of [...colors, storyColor({tag: 'Unknown'})]) {
    assert.match(color, /^#[0-9a-f]{6}$/i)
    assert.ok((luminance(color) + .05) / (luminance('#152030') + .05) >= 4.5, color)
  }
})

test('report charts name an organization without addressing the reader', () => {
  const facts = {ships: 2, lossesByOwner: {player: {ships: 2, stations: 0}}, underFireByOwner: {player: 1}}
  const report = {tag: 'Losses', facts}
  assert.equal(figure(report).legend[0].text, '2 Independent ships destroyed')
  facts.playerOrganization = 'Orion Logistics'
  assert.deepEqual(figure(report).legend.map(row => row.text),
    ['2 Orion Logistics ships destroyed', '1 Orion Logistics target under fire'])
})

const losses = [
  {owner: 'argon', sector: 'Reef', hull: 's', attacker: 'xenon', credits: 80, count: 8, unpriced: 0},
  {owner: 'argon', sector: 'Reef', hull: 'm', attacker: 'unknown', credits: 0, count: 1, unpriced: 1},
  {owner: 'xenon', sector: 'Reef', hull: 'station', attacker: 'argon', credits: 350, count: 1, unpriced: 0},
  {owner: 'argon', sector: 'King’s End', hull: 'l', attacker: 'xenon', credits: 90, count: 1, unpriced: 0}
]
test('value and count use the same loss ledger and change the map leader', () => {
  const value = lossSummary(losses, {metric: 'credits', split: 'sector'})
  assert.deepEqual(value.total, {count: 11, ships: 10, stations: 1, credits: 520, unpriced: 1})
  assert.equal(value.map.Reef.leader, 'xenon')
  assert.equal(value.peak, 350)
  assert.deepEqual(value.rows[1].parts.map(p => [p.id, p.credits]), [["King's End", 90], ['Reef', 80]])
  const count = lossSummary(losses, {metric: 'count', split: 'hull'})
  assert.equal(count.map.Reef.leader, 'argon')
  assert.deepEqual(count.rows[0].parts.map(p => p.count), [8, 1, 1])
  assert.equal(count.peak, 10)
  assert.equal(count.rows[1].destroyed.count, 9)
})

test('sector drilldown keeps map context, filters victims and credits confirmed kills only', () => {
  const options = {channel: 'argon', lossSector: 'Reef', metric: 'credits', split: 'attacker'}
  const view = lossSummary(losses, options)
  assert.equal(view.map["King's End"].credits, 90)
  assert.equal(view.map.Reef.credits, 80)
  assert.equal(view.rows.length, 1)
  assert.equal(view.rows[0].destroyed.stations, 1)
  assert.deepEqual(view.rows[0].parts.map(p => p.id), ['xenon', 'unknown'])
  assert.equal(view.total.unpriced, 1)
  assert.equal(lossSummary(losses, {...options, channel: 'teladi'}).rows.length, 0)
})

test('exchange includes attackers with zero losses and uses one scale for both sides', () => {
  const options = {exchange: true, metric: 'credits', split: 'sector', lossSector: 'Reef'}
  const groups = [...losses, {...losses[0], attacker: 'boron', credits: 500},
    {...losses[0], attacker: 'argon', credits: 1}]
  const view = lossSummary(groups, options)
  assert.equal(view.peak, 581)
  assert.deepEqual(view.rows.map(r => r.id), ['argon', 'boron', 'xenon'])
  const [argon, boron] = view.rows
  assert.equal(argon.destroyed.credits, 350)
  assert.equal(boron.credits, 0)
  assert.equal(boron.destroyed.credits, 500)
  const own = lossSummary(groups, {...options, channel: 'boron', metric: 'count'})
  assert.equal(own.rows.length, 1)
  assert.equal(own.peak, 8)
  assert.equal(own.total.count, 0)
})

test('collapsed segments preserve totals without losing the expanded breakdown', () => {
  const groups = [60, 20, 10, 8, 2, 0].map((credits, i) =>
    ({...losses[0], sector: String(i), count: i + 1, credits, unpriced: credits ? 0 : 1}))
  for (const metric of ['credits', 'count']) {
    const {rows: [row]} = lossSummary(groups, {metric, split: 'sector'})
    const segments = lossSegments(row.parts, metric)
    assert.equal(row.parts.length, 6)
    assert.equal(segments.length, 4)
    assert.equal(segments[3].other, metric === 'credits' ? 2 : 3)
    assert.equal(segments.reduce((sum, p) => sum + p[metric], 0), row[metric])
    assert.deepEqual(segments.slice(0, 3), row.parts.slice(0, 3))
  }
})

test('loss highlights respect the owner and sector and exclude stations from hull roles', () => {
  const groups = [{...losses[0], military: 7, civilian: 1, largest: {credits: 20, code: 'A'}},
    losses[1], losses[2], {...losses[3], civilian: 1, largest: {credits: 90, code: 'B'}}]
  const options = {metric: 'credits', split: 'sector'}
  const view = lossSummary(groups, options)
  assert.deepEqual(view.roles, {military: 7, civilian: 2, unknown: 1})
  assert.equal(view.largest.code, 'B')
  assert.equal(view.contested.id, 'Reef')
  assert.equal(view.contested.count, 9)
  const local = lossSummary(groups, {...options, channel: 'argon', lossSector: 'Reef'})
  assert.equal(local.largest.code, 'A')
  assert.equal(local.contested.count, 8)
  assert.equal(lossSummary(groups, {...options, channel: 'xenon'}).largest, null)
})

test('rank reports by destruction without crediting every participant the whole war', () => {
  const reports = [
    {tag: 'Battle', location: 'Reef', facts: {credits: 999, destroyedCredits: 5, byOwner: {argon: 5}}},
    {tag: 'Battle', location: 'Reef', facts: {credits: 900, destroyedCredits: 0}},
    {tag: 'War', location: 'Sol', facts: {credits: 100, sides: {argon: {credits: 2}},
      breakdown: {Reef: {credits: 30, sides: {argon: {credits: 1}, xenon: {credits: 29, unpriced: 1}}}}}},
    {tag: 'Losses', location: 'Sol', facts: {credits: 400, sectors: ['Reef'], byOwner: {xenon: 400}}}
  ]
  assert.deepEqual(lossStories(reports, '', 'Reef').map(s => s.credits), [30, 5])
  assert.equal(lossStories(reports, '', 'Reef')[0].unpriced, true)
  assert.deepEqual(lossStories(reports, 'argon', 'Reef').map(s => s.credits), [5, 1])
  assert.deepEqual(lossStories(reports, 'argon', '').map(s => s.credits), [5, 2])
  assert.equal(lossStories(reports, 'teladi', '').length, 0)
})

test('the live indicator distinguishes native frame cost from per-call timing', () => {
  assert.equal(performanceNote(undefined), '')
  assert.equal(performanceNote({count: 0}), '')
  const note = performanceNote({windowSeconds: 60, count: 120, meanMs: .01, maxMs: 1.1, p99UpperMs: .25,
    overHalfMs: 2, overOneMs: 1, stages: {snapshot: {count: 3, meanMs: .25, maxMs: .31}},
    session: {maxMs: 1.2, overOneMs: 4}})
  assert.match(note, /120 UI frames/)
  assert.match(note, /p99 ≤ 0\.250 ms/)
  assert.match(note, /Snapshot \(3\) · 0\.250 ms \/ 0\.310 ms/)
  assert.match(note, /4 frames above 1 ms/)
})

test('collection diagnostics distinguish a partial sweep, a quiet sector and a gap', () => {
  const p = {count: 100, stages: {map: {count: 90, meanMs: 0.001, maxMs: .02}}, session: {}}
  const c = {available: true, launches: 3}
  assert.match(performanceNote(p, c), /Waiting for a complete fleet survey/)
  const note = performanceNote(p, {...c, fleetTime: 0, fleetShips: 0, fleetSectors: 1, missed: 2})
  assert.match(note, /0 ships in 1 sectors?/)
  assert.match(note, /Launches · 3$/m)
  assert.match(note, /Analytics gaps · 2/)
  assert.match(performanceNote(p, {available: false}), /channel unavailable/)
})

test('reader shows compact credits and keeps the original quantities on hover', () => {
  const story = {tag: 'Shortage', creditLabel: '37M Cr', facts: {
    credits: 37212450, target: 185222, current: 5914, incoming: 1258, uncovered: 178050}}
  assert.match(articleNote(story), /^37M Cr/)
  assert.equal(exactFigures(story),
    '37,212,450 Cr · Target 185,222 · In stock 5,914 · Incoming 1,258 · Uncovered 178,050')
  assert.equal(exactFigures({tag: 'Briefing'}), '')
})

test('the reader explains the valuation used for each shortage', () => {
  const story = {tag: 'Shortage', facts: {credits: 1000000}}
  assert.match(articleNote(story), /before incoming/)
  for (const incoming of [0, 73]) {
    story.facts.incoming = incoming
    assert.match(articleNote(story), /after deducting reserved incoming/)
  }
  assert.equal(articleNote({tag: 'Deliver', reward: '100 Cr'}), '100 Cr')
})

test('every channel has a distinct color that reads on the page background', () => {
  const colors = Object.keys(blocs).map(color)
  assert.equal(new Set(colors).size, colors.length)
  assert.ok(!colors.includes(color('khaak')))
  // Faction marks need 3:1 contrast.
  for (const c of colors) assert.ok((luminance(c) + .05) / (luminance('#070b12') + .05) >= 3, c)
})

test('every page writes a loss the same way', () => {
  assert.equal(amount({credits: 12e6, unpriced: 0, ships: 2}), '12M Cr')
  assert.equal(amount({credits: 12e6, unpriced: 1, ships: 2}), '≥ 12M Cr')
  assert.equal(amount({credits: 0, unpriced: 0, count: 1}), 'Unpriced')
  assert.equal(amount({credits: 0, unpriced: 0, ships: 0, stations: 0}), 'None')
})

test('credit labels round down like figures.py', () => {
  assert.deepEqual([145999563, 37212450, 2057000, 987, 1e9].map(compact),
    ['145M Cr', '37M Cr', '2.05M Cr', '985 Cr', '1B Cr'])
})

test('loss charts use counts and never guess an owner', () => {
  const facts = {start: 1, periodStart: 1, ships: 4, stations: 0, targets: 6, byOwner: {xenon: 9e6, argon: 1e6}}
  const total = f => f.units.reduce((n, u) => n + u.n, 0)
  // Reports written before 1.08 have credits by owner but no counts.
  const old = figure({tag: 'Losses', facts})
  assert.deepEqual(old.units, [{id: 'mixed', n: 4}, {id: null, n: 2}])
  const lossesByOwner = {argon: {ships: 1, stations: 0}, xenon: {ships: 3, stations: 0}}
  const counted = figure({tag: 'Losses', facts: {...facts, lossesByOwner}})
  assert.deepEqual(counted.units[0], {id: 'xenon', n: 3})
  assert.equal(counted.legend[1].text, '1 Argon ship destroyed')
  assert.equal(total(counted), 6)
  // Targets are reset every half hour, so later periods cannot be compared with all losses.
  assert.equal(total(figure({tag: 'Losses', facts: {...facts, lossesByOwner, periodStart: 1801}})), 4)
  assert.ok(figure({tag: 'Losses', facts: {...facts, ships: 5000}}).bar)
  assert.equal(figure({tag: 'Diplomacy', facts: {}}), null)
})

test('charts do not change the story', () => {
  const facts = {byOwner: {argon: 5, xenon: 9}, ships: 3, factions: ['argon', 'xenon'], credits: 14}
  for (const item of [{tag: 'Losses', facts}, {tag: 'War', facts: {sides: {argon: {ships: 1, credits: 5}, xenon: {ships: 2, credits: 9}}}}, {tag: 'Dispatch'}]) {
    const before = structuredClone(item)
    figure(item)
    assert.deepEqual(item, before)
  }
})

test('stories cover every listed sector, but a briefing covers none', () => {
  assert.deepEqual(sectorsOf({location: 'Heretic’s End', facts: {sectors: ['Reef', "Heretic's End"]}}), ["Heretic's End", 'Reef'])
  assert.deepEqual(sectorsOf({location: 'GalNet', facts: {sectors: {argon: 3}}}), ['GalNet'])
})

test('relations show the worse of two one-way views', () => {
  const rows = [{id: 'argon', relations: {boron: 'A', xenon: 'W'}}, {id: 'boron', relations: {argon: 'N', xenon: 'W'}},
    {id: 'xenon', relations: {argon: 'W', boron: 'W'}}]
  assert.equal(stance(rows, 'argon', 'boron'), 'N')
  const text = Object.fromEntries(relationSummary(rows, '').map(r => [r.state, r.text]))
  assert.equal(text.W, 'Xenon with everyone')
  assert.equal(relationSummary(rows, 'argon').find(r => r.state === 'A').text, 'Boron')
})

const majors = Object.keys(blocs), neutral = Object.fromEntries(majors.map(id => [id, 'N']))
function sample() {
  return {schema: 1, session: 'a', ship: 'Scout', sector: 'Heretic’s End', time: 123,
    factions: majors.map(id => ({id, sectors: 8, relations: {...neutral}})), offers: 2, mission: null, news: []}
}

test('a page without data says why and shows nothing that reads as news', () => {
  for (const [reason, status, line] of [[undefined, 'Loading', /^Loading the latest reports…$/], ['slow', 'Loading', /^Still loading/],
    ['game', 'No game yet', /^Load a save to start receiving news\.$/], ['offline', 'Offline', /not running\.$/], ['later', 'Loading', /^Loading/]]) {
    const blank = waiting(reason), text = waitingFor(blank)
    assert.equal(text.status, status)
    assert.match(text.line, line)
    for (const list of ['news', 'missions', 'factions']) assert.deepEqual(blank[list], [])
    assert.equal(validFrame(blank), false)
  }
  assert.equal(edition(sample()).waiting, undefined)
})

test('show server stories with both versions intact and no browser-generated copies', () => {
  const frame = sample()
  assert.equal(validFrame(frame), true)
  const story = {id: 45, tag: 'Dispatch', title: 'Rewritten', body: 'Copy', channels: ['argon'], time: 60, original: {title: 'Original', body: 'Source'}}
  frame.news = [story, null]
  assert.deepEqual(edition(frame).news, [story])
  frame.factions[0].sectors++
  assert.deepEqual(edition(frame).news, [story])
})

test('reject invalid snapshots before display', () => {
  const frame = sample()
  assert.equal(validFrame(null), false)
  assert.equal(validFrame({...frame, schema: 2}), false)
  frame.factions[0].relations.argon = 'unknown'
  assert.equal(validFrame(frame), false)
})

test('war footing reads from the chosen side', () => {
  const side = (ships, credits, stations = 0) => ({ships, stations, credits, capitals: 0, civil: 0})
  const war = {fronts: [{sides: {paranid: side(36, 142_941_841), xenon: side(9, 3_057_722)}, sectors: ['Reef']},
    {sides: {holyorder: side(0, 0), paranid: side(2, 4_000_000)}, sectors: []},
    {sides: {argon: side(1, 1000), xenon: side(4, 9_000_000, 1)}, sectors: []}]}
  const all = footing(war)
  assert.deepEqual(all.rows.map(r => [r.us, r.them]), [['paranid', 'xenon'], ['paranid', 'holyorder'], ['xenon', 'argon']])
  assert.equal(all.peak, 142_941_841)
  const xenon = footing(war, 'xenon')
  assert.deepEqual(xenon.rows.map(r => [r.us, r.them, r.lost.ships, r.won.ships]), [['xenon', 'paranid', 9, 36], ['xenon', 'argon', 4, 1]])
  assert.equal(footingSummary(xenon, '1').replaceAll('\u00a0', ' '),
    'Destroyed more than it lost in the last hour. Lost 13 ships and 1 station worth 12M Cr and destroyed 37 ships worth 140M Cr.')
  assert.match(footingSummary(footing(war, 'boron'), '2'), /^No confirmed losses/)
  assert.deepEqual(footing(undefined).rows, [])
  assert.deepEqual(belligerents({tag: 'Losses', channels: ['argon', 'boron'], facts: {attacker: 'xenon', outcome: {loser: 'paranid', winner: 'xenon'}}}, war),
    ['paranid', 'xenon', 'argon'])
  assert.deepEqual(belligerents({tag: 'Shortage', channels: ['argon']}, war), [])
})

test('Emperor’s Pride IV has faction fills for losses and matching outlines for other hits', () => {
  const facts = {ships: 45, stations: 0, targets: 106, underFireByOwner: {xenon: 61},
    lossesByOwner: {paranid: {ships: 36, stations: 0}, xenon: {ships: 9, stations: 0}}}
  const small = figure({tag: 'Losses', facts: {...facts, underFireByOwner: {xenon: 2}, lossesByOwner: {paranid: {ships: 6, stations: 0}, xenon: {ships: 9, stations: 0}}}})
  assert.deepEqual(small.units, [{id: 'xenon', n: 9}, {id: 'paranid', n: 6}, {id: 'xenon', n: 2, outline: true}])
  assert.equal(small.legend[2].outline, true)
  // Nobody counts a hundred marks, so a large battle gets one bar for each side.
  const chart = figure({tag: 'Losses', facts: {...facts, byOwner: {paranid: 9e6}}})
  assert.equal(chart.units, undefined)
  assert.deepEqual(chart.sides.map(s => [s.id, s.lost, s.hit, s.value, s.text]), [['paranid', 36, 0, '9M Cr', '36 ships destroyed'],
    ['xenon', 9, 61, '', '9 ships destroyed · 61 more under fire']])
  assert.equal(chart.peak, 70)
  const outside = figure({tag: 'Battle', facts: {...facts, underFireByOwner: {argon: 200}}}).sides.at(-1)
  assert.deepEqual([outside.id, outside.lost, outside.hit, outside.text], ['argon', 0, 200, '200 under fire'])
  for (const id of ['khaak', 'pioneers', 'player', 'freesplit', 'scaleplate']) assert.notEqual(color(id), color('mixed'))
})

test('zero and partial valuations cannot decide the war and limited history is labeled', () => {
  const side = {credits: 0, ships: 1, stations: 0}
  for (const credits of [0, 1e6]) {
    const war = {since: 3600, fronts: [{sides: {paranid: {...side, credits, unpriced: 1}, xenon: side}}]}
    assert.match(footingSummary(footing(war, 'xenon'), 2, 5000), /^Incomplete valuations since the first recorded loss at 01:00/)
  }
})

test('new report types keep their figures', () => {
  const sides = {paranid: {ships: 3, stations: 0, credits: 9e6}, xenon: {ships: 1, stations: 0, credits: 1e6}}
  const war = {tag: 'War', channels: [], facts: {credits: 9e6, loser: 'paranid', winner: 'xenon', sides}}
  assert.deepEqual(figure(war).units, [{id: 'paranid', n: 3}, {id: 'xenon', n: 1}])
  const updated = {...war, facts: {sides, credits: 10e6}}
  assert.deepEqual(figure(updated).units, figure(war).units)
  assert.equal(worth(updated), '10M Cr')
  assert.equal(worth(war), '9M Cr')
  assert.equal(figure({tag: 'Trade', channels: []}), null)
  assert.equal(kind({tag: 'Intel', facts: {}}), 'Intelligence')
})

test('campaign losses scale to the largest side even if control never changes', () => {
  const item = {tag: 'Contest', channels: ['xenon', 'teladi'], facts: {parties: ['freesplit', 'teladi', 'xenon'],
    tenure: [['xenon', 1, 900]], credits: 40043344, shipLosses: {
      xenon: {ships: 2, military: 2, civil: 0, credits: 832697, models: {'M fighter': 2}},
      teladi: {ships: 10, military: 5, civil: 5, credits: 12164013, models: {Fighter: 5, Trader: 5}},
      freesplit: {ships: 15, military: 4, civil: 11, credits: 27046634, models: {Buffalo: 1, Other: 14}}}}}
  assert.equal(figure(item), null)
  const stats = campaignStats(item)
  assert.equal(stats.peak, 15)
  assert.equal(stats.total, '27 ships lost')
  assert.equal(stats.value, '40M Cr')
  assert.equal(stats.unknown, false)
  assert.deepEqual(stats.sides.map(s => s.id), ['freesplit', 'teladi', 'xenon'])
  assert.equal(stats.sides[2].models, 'M fighter × 2')
  assert.deepEqual(involved(item), ['freesplit', 'teladi', 'xenon'])
  assert.equal(campaignStats({tag: 'Contest', facts: {}}), null)
})

test('campaign surveys distinguish no observed warships from missing readings and unknown outcomes', () => {
  const item = {tag: 'Contest', facts: {assaults: [
    {start: 60, end: 600, attacker: 'teladi', outcome: 'retreat', reason: 'expired', lost: 5,
      before: {time: 58, counts: {xenon: 32}}, peak: {time: 122, counts: {teladi: 4, xenon: 32}},
      during: {time: 580, counts: {teladi: 0, xenon: 30}}},
    {start: 1100, attacker: 'teladi', during: {time: 1110, counts: {xenon: 27}}}
  ]}}
  const {sides, assaults} = campaignStats(item)
  assert.equal(sides.length, 0)
  assert.match(assaults[0].text, /Withdrew before establishing a station · 5 ships lost/)
  assert.equal(assaults[0].surveys[2].counts, 'Teladi 0 · Xenon 30')
  assert.equal(assaults[1].surveys.length, 1)
  assert.equal(assaults[1].text, 'Attack ordered')
})

test('hidden intelligence selects only public ship figures and discards private survey data', () => {
  const side = {ships: 1, civil: 0, military: 0, credits: 0, unpriced: 1, models: {Unidentified: 1}}
  const item = {tag: 'Contest', channels: ['argon', 'xenon'], creditLabel: '100M Cr', facts: {
    parties: ['xenon', 'argon'], shipLosses: {xenon: side}, assaults: [{attacker: 'xenon', start: 0}],
    public: {parties: ['argon'], channels: ['argon'], credits: 0, unpriced: 1, shipLosses: {argon: side}}}}
  const [publicItem] = withoutIntel([item])
  assert.doesNotMatch(JSON.stringify(publicItem), /xenon|assaults|100M/)
  const stats = campaignStats(publicItem)
  assert.equal(stats.value, 'Unpriced')
  assert.equal(stats.unknown, true)
  assert.equal(stats.sides[0].unknown, 1)
  assert.deepEqual(stats.assaults, [])
})

test('a contested sector shows who held it and can be told without intelligence', () => {
  const report = (id, tag, time) => ({id, tag, time, location: 'Reef', title: tag, body: '', channels: []})
  const story = {id: 9, tag: 'Contest', time: 9000, location: 'Reef', title: 'Argon attacks', body: 'Secret plan', original: {title: 'Draft'},
    channels: ['argon', 'split'], dispatches: [report(1, 'Territory', 3600), report(2, 'Intel', 9000)],
    facts: {parties: ['argon', 'split'], tenure: [['split', 0, 3600], ['ownerless', 3600, 7200], ['split', 7200, 9000]],
      public: {title: 'Zyarth retakes Reef', body: 'Public', channels: ['split'], parties: ['split'], time: 7200}}}
  const chart = figure(story)
  assert.deepEqual(chart.bar[1], {id: null, n: 3600, outline: true})
  assert.deepEqual(chart.legend.map(r => [r.text, r.value]),
    [['Held by Zyarth', '00:00–01:00'], ['Unclaimed', '01:00–02:00'], ['Held by Zyarth', 'since 02:00']])
  assert.equal(kind(story), 'Contested sector')
  const [told] = withoutIntel([report(3, 'Intel', 9500), story])
  assert.equal(told.title, 'Zyarth retakes Reef')
  assert.equal(told.time, 7200)
  assert.doesNotMatch(JSON.stringify(told), /argon|Argon|Secret|Draft|Intel/)
  assert.deepEqual(withoutIntel([{...story, facts: {...story.facts, public: null}}]).map(n => n.id), [1])
  assert.equal(story.dispatches.length, 2)
  const ranked = [report(4, 'War', 100), report(5, 'Losses', 9000)]
  assert.deepEqual(withoutIntel(ranked), ranked)
})

test('hidden intelligence cannot retain private model copy or expose it through Read original', () => {
  const report = {title:'Private headline', body:'Private movements', editor:'Private editor', status:'rewritten',
    original:{title:'Private plans', body:'Private forces'}, facts:{public:{title:'Public headline'}}}
  for (const tag of ['Contest', 'Losses', 'Territory']) {
    const [publicCopy] = withoutIntel([{...report, tag}])
    assert.equal(publicCopy.title, 'Public headline')
    assert.equal(publicCopy.status, 'original')
    assert.equal(publicCopy.original, undefined)
    assert.doesNotMatch(JSON.stringify(publicCopy), /Private/)
  }
  assert.deepEqual(withoutIntel([{...report, tag:'Intel'}]), [])
  assert.equal(withoutIntel([{...report, tag:'War', facts:{}}])[0].body, report.body)
})

test('hidden intelligence turns a battle told from fleet surveys back into its report of the losses', () => {
  const battle = {id: 1, tag: 'Losses', time: 9000, title: 'Paranid outnumbered 2 to 1', body: '34 warships', notes: ['Surveys'], location: 'Reef',
    facts: {start: 60, credits: 5, stations: 1, timeline: [{time: 1, text: '34 warships'}],
      public: {title: 'Holy Order destroys a station', body: 'Losses', notes: [], timeline: [{time: 2, text: 'A station fell'}]}}}
  const [shown] = withoutIntel([battle])
  assert.equal(shown.title, 'Holy Order destroys a station')
  assert.deepEqual([shown.id, shown.time, shown.facts.credits, shown.facts.stations], [1, 9000, 5, 1])
  assert.equal(shown.facts.timeline[0].text, 'A station fell')
  assert.doesNotMatch(JSON.stringify(shown), /warships|outnumbered|Surveys/)
  const [edited] = withoutIntel([{...battle, status: 'rewritten', original: {title: battle.title, body: battle.body}}])
  assert.equal(edited.status, 'original')
  assert.equal(edited.original, undefined)
  assert.doesNotMatch(JSON.stringify(edited), /warships|outnumbered|Surveys/)
  assert.equal(battle.title, 'Paranid outnumbered 2 to 1')
  // The same battle inside a war report, and a takeover that counts the attempts before it.
  const [war] = withoutIntel([{id: 2, tag: 'War', facts: {}, dispatches: [battle, {id: 3, tag: 'Intel'}]}])
  assert.deepEqual(war.dispatches.map(d => d.title), ['Holy Order destroys a station'])
  const [claim] = withoutIntel([{id: 4, tag: 'Territory', title: 'Boron claims Reef on 3rd attempt', facts: {current: 'boron', public: {title: 'Boron claims Reef', body: ''}}}])
  assert.deepEqual([claim.title, claim.facts.current, claim.facts.timeline], ['Boron claims Reef', 'boron', null])
  // Related reports under a story that has nothing to hide itself.
  const lead = {id: 6, tag: 'Trade', facts: {}, thread: [
    {id: 1, tag: 'Losses', title: '48 warships', open: 'Battle report'}, {id: 3, tag: 'Intel', title: 'Plans'}, {id: 7, tag: 'Losses', title: 'Three ships lost'}]}
  const [plain] = withoutIntel([lead])
  assert.deepEqual(plain.thread, [{id: 1, tag: 'Losses', title: 'Battle report'}, {id: 7, tag: 'Losses', title: 'Three ships lost'}])
  assert.notEqual(JSON.stringify(plain), JSON.stringify(lead), 'the reader draws it again')
  // Lists that carry only a headline.
  assert.equal(withoutIntel([{id: 5, tag: 'Losses', title: 'Secret', facts: {credits: 1, public: {title: 'Open'}}}])[0].title, 'Open')
})

test('a story says which period its figures cover', () => {
  const item = {tag: 'Losses', time: 18 * 3600 + 29 * 60, facts: {start: 16 * 3600 + 12 * 60, ongoing: true}}
  assert.equal(coverage(item), 'Since 16:12 · latest 18:29 · 2 h 17 min')
  assert.equal(coverage({...item, tag: 'War', facts: {start: 16 * 3600 + 29 * 60}}), '16:29 to 18:29 · 2 h')
  assert.equal(coverage({...item, tag: 'Shortage'}), '')
  assert.equal(coverage({tag: 'Losses', time: 50, facts: {}}), '')
})

test('the sector total includes factions without a channel and unclaimed space', () => {
  const owners = {A: 'argon', B: 'argon', C: 'freesplit', D: 'ownerless'}
  assert.deepEqual(sectorTally(owners, 2), {total: 4, text: '4 sectors: 2 held by the factions listed here, 1 by others, 1 unclaimed'})
  assert.equal(sectorTally(undefined, 9).total, 9)
})

test('hidden intelligence uses only the public time range, even on older stories', () => {
  const story = {tag: 'Contest', time: 10800, facts: {start: 60, credits: 999, playerOrganization: 'Free Frontier', tenure: [['argon', 60, 10800]],
    public: {start: 3600, time: 7200, credits: 200, tenure: [['split', 3600, 7200]]}}}
  const [shown] = withoutIntel([story])
  assert.equal(coverage(shown), '01:00 to 02:00 · 1 h')
  assert.deepEqual(shown.facts.tenure, [['split', 3600, 7200]])
  assert.equal(shown.facts.credits, 200)
  assert.equal(shown.facts.playerOrganization, 'Free Frontier')
  assert.equal(story.facts.start, 60)
  delete story.facts.public.start
  assert.equal(coverage(withoutIntel([story])[0]), '')
})

test('a change of owner is a capture only when confirmed, and hidden intelligence takes its timeline along', () => {
  assert.equal(kind({tag: 'Capture', facts: {}}), 'Ownership transfer')
  assert.equal(kind({tag: 'Capture', facts: {confirmedCapture: true}}), 'Capture')
  const story = {id: 1, tag: 'Contest', facts: {timeline: [{time: 1, text: 'Secret'}], public: {title: 'Open'}}}
  assert.equal(withoutIntel([story])[0].facts.timeline, null)
  assert.equal(withoutIntel([{...story, facts: {...story.facts, public: {title: 'Open', timeline: [{time: 1, text: 'Told'}]}}}])[0].facts.timeline[0].text, 'Told')
})
