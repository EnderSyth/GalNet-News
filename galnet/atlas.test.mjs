import test from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {openAtlas, fit, place, inside, sectorAt, distance, discovered, describe, fleets, strength, search, territories, track, along, zoomAt, scaleBar,
  currentSurvey, detailSector, mapIndex, contactColor, territoryColor, panKeys} from './atlas.mjs'

const real = openAtlas(JSON.parse(readFileSync(new URL('./atlas.json', import.meta.url), 'utf8')))
const ship = (id, more = {}) => ({id, size: 's', role: 'fight', owner: 'player', sector: 'a', x: 0, y: 0, leader: '', docked: false, name: id, ...more})

test('contact colors reflect player relations unless faction colors are selected', () => {
  const npc = {owner: 'teladi', stance: 'neutral'}
  assert.equal(contactColor(npc), '#0095ff')
  assert.equal(contactColor({...npc, stance: 'enemy'}), '#ff9999')
  assert.equal(contactColor({...npc, stance: 'hostile'}), '#ff0000')
  assert.equal(contactColor(npc, true), territoryColor('teladi'))
  assert.equal(contactColor(ship('me'), true, true), '#ccffcc')
  assert.equal(contactColor(ship('mine')), '#4dff4d')
  assert.equal(contactColor({owner:'xenon'}), '#ff0000')
  assert.equal(contactColor({owner:'xenon', stance:'neutral'}), '#0095ff')
  assert.notEqual(territoryColor('ownerless'), territoryColor(undefined))
})

test('every gate and highway is drawn inside its own sector, with north up', () => {
  for (const s of real.sectors) {
    for (const [x, y] of [...s.gates.map(g => [g.x, g.y]), ...s.roads.flat()]) assert.ok(inside(s, ...place(s, x, y)), s.name)
    assert.equal(sectorAt(real, s.x, s.y), s)
    assert.ok(place(s, s.center[0], s.center[1] + 10)[1] < s.y)
  }
  assert.equal(sectorAt(real, 9999, 0), null)
})

test('stations widen a sector up to a limit, and strays stay on the hexagon', () => {
  const s = real.byName.get('Argon Prime')
  fit(real, [{sector: s.id, x: 200, y: 0}, {sector: 'elsewhere', x: 1, y: 1}])
  assert.equal(s.extent, 200)
  fit(real, [{sector: s.id, x: 9000, y: 0}])
  assert.equal(s.extent, s.base * 1.6)
  assert.ok(inside(s, ...place(s, 9000, 0)))
  fit(real, [])
  assert.equal(s.extent, s.base)
})

test('counts sector crossings and copes with unknown sectors', () => {
  const id = name => real.byName.get(name).id
  assert.equal(distance(real, id('Argon Prime'), id('Argon Prime')), 0)
  assert.equal(distance(real, id('Argon Prime'), id('The Reach')), 1)
  assert.equal(distance(real, id('Argon Prime'), 'nowhere'), null)
  assert.ok(real.sectors.every(s => distance(real, id('Argon Prime'), s.id) != null))
})

test('hides only what the game says is undiscovered', () => {
  assert.equal(discovered(real, null).sectors.size, 0)
  assert.equal(discovered(real, {sectors: []}).links.size, 0)
  const s = real.byName.get('Argon Prime'), [gate, other] = s.gates
  const seen = discovered(real, {sectors: [s.id], gates: [[s.id, gate.x + 1, gate.y - 1]]})
  assert.ok(seen.sectors.has(s.id) && !seen.sectors.has('x'))
  assert.ok(seen.gate(s.id, gate.x, gate.y))
  assert.ok(!seen.gate(s.id, other.x, other.y))
})

test('distance requires both discovered gates and every intermediate sector', () => {
  const a = real.byName.get('Argon Prime').id, b = real.byName.get('The Reach').id
  const {ends} = real.links.find(l => l.kind === 'gate' && [a, b].every(id => l.ends.some(e => e[0] === id)))
  const travel = (sectors, gates) => distance(real, a, b, discovered(real, {sectors, gates}).routes)
  assert.equal(travel([a, b], []), null)
  assert.equal(travel([a, b], ends.slice(0, 1)), null)
  assert.equal(travel([a], ends), null)
  assert.equal(travel([a, b], ends), 1)
})

test('the heartbeat alone cannot keep old ships alive', () => {
  const f = {time: 100, surveyed: {player: 99, own: 99, contacts: 84, space: 20, stations: 20},
    ships: [ship('mine'), ship('other', {owner: 'boron'})], stations: [], sectors: ['a'], gates: []}
  assert.deepEqual(currentSurvey(f).ships.map(s => s.id), ['mine'])
  assert.deepEqual(currentSurvey(f).missing, ['contacts'])
  assert.equal(currentSurvey({...f, time: 80}).ships.length, 0)
  assert.deepEqual(currentSurvey({...f, time: 115}).sectors, [])
})

test('rounded survey stamps stay live without admitting future or overlong surveys', () => {
  const time = 50075.50127270002
  const frame = {time, surveyed: {player: 50075.501273, own: time, contacts: time, stations: time, space: time},
    player: {sector: 'a'}, ships: [], stations: [], sectors: [], gates: []}
  for (const key of Object.keys(frame.surveyed)) {
    const stamp = delta => currentSurvey({...frame, surveyed: {...frame.surveyed, [key]: time + delta}})
    assert.deepEqual(stamp(.5e-6).missing, [])
    assert.deepEqual(stamp(2e-6).missing, [key])
    assert.deepEqual(stamp(NaN).missing, [key])
  }
  const performance = {sections: {player: {seconds: 15.0000001}}}
  assert.equal(currentSurvey({...frame, performance}).player, null)
})

test('a passenger inherits the unique nearby ship ID while retaining the player position', () => {
  const sector = real.byName.get('Argon Prime').id
  const player = {sector, x: 78.6, y: 44.7, id: '', name: ''}
  const misfit = ship('JWB-097', {sector, x: 77.5, y: 44.7, name: 'Misfit'})
  const frame = {time: 100, surveyed: {player: 100, own: 95, contacts: 95, stations: 90, space: 90},
    player, ships: [misfit], stations: [], sectors: [], gates: []}
  const news = {sector: 'Argon Prime', ship: 'Misfit', time: 98}
  const resolve = (changes, overlay = news) => currentSurvey({...frame, ...changes}, overlay, real).player
  const aboard = {...player, id: misfit.id, name: misfit.name}
  assert.deepEqual(resolve({}), aboard)
  assert.equal(player.id, '')
  assert.deepEqual(resolve({ships: [{...misfit, docked: true}]}), aboard)
  const pilot = {...player, id: 'AAA-001', name: 'Other'}
  assert.deepEqual(resolve({player: pilot}), pilot)
  const twin = {...misfit, id: 'AAA-002'}
  assert.deepEqual(resolve({ships: [misfit, twin]}), player)
  assert.deepEqual(resolve({ships: [misfit, {...twin, x: 20}]}), aboard)
  assert.deepEqual(resolve({ships: [{...misfit, sector: 'elsewhere'}]}), player)
  assert.deepEqual(resolve({ships: [{...misfit, x: 20}]}), player)
  assert.deepEqual(resolve({stations: [{...twin, kind: 'factory'}]}), player)
  assert.deepEqual(resolve({truncated: ['own']}), player)
  assert.deepEqual(resolve({surveyed: {...frame.surveyed, contacts: 80}}), player)
  assert.equal(resolve({surveyed: {...frame.surveyed, player: 80}}), null)
  for (const change of [{ship: 'Mis'}, {sector: 'The Reach'}, {time: 101}, {time: 80}])
    assert.deepEqual(resolve({}, {...news, ...change}), player)
  assert.deepEqual(resolve({session: 'reloaded'}, null), player)
})

test('zoom only admits one detail sector and keeps landmarks and selected IDs indexed', () => {
  const visible = [{s: {id: 'a'}, r: 160, at: [80, 100]}, {s: {id: 'b'}, r: 160, at: [300, 100]}]
  assert.equal(detailSector(visible, null, 600, 200), 'b')
  assert.equal(detailSector(visible, 'a', 600, 200), 'a')
  assert.equal(detailSector(visible.map(s => ({...s, r: 30})), 'a', 600, 200), null)
  const index = mapIndex({ships: [ship('mine'), ship('remote', {sector: 'b'})],
    stations: [{id: 'W', sector: 'b', kind: 'wharf'}, {id: 'Y', sector: 'a', kind: 'shipyard'}]})
  assert.equal(index.landmarks.length, 2)
  assert.equal(index.bySector.get('a').length, 1)
  assert.equal(index.byId.get('remote').sector, 'b')
})

test('groups fleets under their top leader, even with a loop', () => {
  const groups = fleets([ship('C', {leader: 'B'}), ship('B', {leader: 'A'}), ship('A', {size: 'xl'}), ship('Z'),
    ship('X', {owner: 'xenon'}), ship('P', {leader: 'Q'}), ship('Q', {leader: 'P'}), ship('R', {leader: 'GONE'})])
  assert.equal(groups[0].lead.id, 'A')
  assert.deepEqual(groups[0].wing.map(s => s.id).sort(), ['B', 'C'])
  assert.equal(groups.reduce((n, g) => n + 1 + g.wing.length, 0), 7)
})

test('totals each side and describes objects', () => {
  assert.deepEqual(strength([ship('1', {owner: 'xenon'}), ship('2', {owner: 'xenon', role: 'mine'}), ship('3')]),
    [{owner: 'player', ships: 1, armed: 1}, {owner: 'xenon', ships: 2, armed: 1}])
  assert.equal(describe(ship('1', {size: 'xl', role: 'trade'})), 'Trade ship, size XL')
  assert.equal(describe({kind: 'wharf'}), 'Wharf')
})

test('finds sectors, codes and your own property first', () => {
  const s = real.byName.get('Argon Prime')
  const live = {ships: [ship('ARG-001', {name: 'Hauler', owner: 'argon', sector: s.id}), ship('MIN-001', {name: 'Argosy', sector: s.id}),
    ship('LST-001', {name: 'Argon lost', sector: 'gone'})], stations: []}
  assert.deepEqual(search(' arg', real, live).slice(0, 3).map(r => r.item.name), ['Argon Prime', 'Argosy', 'Hauler'])
  assert.equal(search('argon prime', real, live, () => false).length, 0)
  assert.equal(search('arg', real, live, () => false).length, 0)
  assert.deepEqual(search('  ', real, live), [])
})

test('ships glide between readings but jump across sectors', () => {
  let paths = track(new Map(), [ship('A')], 0, 1000)
  assert.deepEqual(along(paths.get('A'), 0), [0, 0])
  paths = track(paths, [ship('A', {x: 10})], 1000, 1000)
  assert.deepEqual(along(paths.get('A'), 1500), [5, 0])
  assert.equal(paths.get('A').heading, Math.PI / 2)
  const still = track(paths, [ship('A', {x: 10})], 1500, 1000)
  assert.deepEqual(along(still.get('A'), 1500), [5, 0])
  const moved = track(paths, [ship('A', {x: 10, sector: 'b'})], 1500, 1000)
  assert.deepEqual(along(moved.get('A'), 1500), [10, 0])
  assert.equal(track(paths, [], 1500, 1000).size, 0)
})

test('WASD taps move in screen directions at any zoom and release stops movement', () => {
  const keys = panKeys()
  for (const k of [2, 1200]) {
    for (const [key, x, y] of [['w', 0, -12], ['A', -12, 0], ['S', 0, 12], ['d', 12, 0]]) {
      assert.ok(keys.press({key}))
      const view = keys.move({x: 0, y: 0, k}, 0)
      assert.deepEqual(view, {x: x / k, y: y / k, k})
      keys.release({key: key.toLowerCase()}, 1)
      assert.equal(keys.move(view, 20), view)
    }
  }
})

test('holding diagonal keys uses the same speed as a single key at different frame rates', () => {
  for (const step of [10, 25]) {
    const keys = panKeys()
    keys.press({key: 'w'})
    keys.press({key: 'd'})
    let v = keys.move({x: 0, y: 0, k: 4}, 0)
    for (let ms = step; ms <= 100; ms += step) v = keys.move(v, ms)
    assert.equal(v.x, -v.y)
    assert.ok(Math.abs(Math.hypot(v.x, v.y) * v.k - 72) < 1e-6)
    assert.ok(keys.release({key: 'w'}, 100))
    assert.deepEqual(keys.move(v, 110), {...v, x: v.x + 1.5})
  }
})

test('opposite keys cancel, delays are bounded and clearing held keys prevents drift', () => {
  const keys = panKeys(), start = {x: 0, y: 0, k: 1}
  keys.press({key: 'a'})
  keys.press({key: 'd'})
  assert.equal(keys.move(start, 0), start)
  assert.ok(keys.release({key: 'a'}, 3000))
  assert.equal(keys.move(start, 3010).x, 6)
  assert.equal(keys.move(start, 9000).x, 30)
  keys.clear()
  assert.equal(keys.move(start, 9010), start)
})

test('WASD leaves system shortcuts and text composition alone and ignores repeat events', () => {
  const keys = panKeys()
  for (const flag of ['ctrlKey', 'metaKey', 'altKey', 'isComposing', 'defaultPrevented', 'repeat']) {
    assert.equal(keys.press({key: 'w', [flag]: true}), false)
  }
  assert.equal(keys.press({key: 'f'}), false)
  assert.equal(keys.press({key: 'W', shiftKey: true}), true)
  assert.equal(keys.press({key: 'w'}), false)
})

test('zoom keeps the point under the pointer, within limits', () => {
  const view = {x: 10, y: 20, k: 2}, next = zoomAt(view, 2, 100, 50, 1, 100)
  assert.equal(next.k, 4)
  assert.equal(next.x + 100 / next.k, view.x + 100 / view.k)
  assert.equal(next.y + 50 / next.k, view.y + 50 / view.k)
  assert.equal(zoomAt(view, 1000, 0, 0, 1, 100).k, 100)
})

test('scale bar uses round distances', () => {
  assert.deepEqual(scaleBar(1, 120), {km: 100, pixels: 100})
  assert.equal(scaleBar(4, 120).km, 20)
  assert.equal(scaleBar(300, 120).km, .2)
})

test('names connected holdings and skips outposts', () => {
  const a = real.byName.get('Argon Prime'), linked = [a.id, ...real.near.get(a.id)]
  const held = territories(real, s => linked.includes(s.id) ? 'argon' : s.name === 'Saturn 2' ? 'xenon' : 'ownerless')
  assert.deepEqual(held.map(t => [t.owner, t.size]), [['argon', linked.length]])
  assert.ok(linked.includes(held[0].at.id))
})
