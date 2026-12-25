import test from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {iconOf, known} from './icons.mjs'

const names = JSON.parse(readFileSync(new URL('./iconnames.json', import.meta.url)))
const all = () => true
const ship = (name, size, role = 'fight', more = {}) => iconOf({name, size, role, ...more}, names, all)
const station = (name, kind, more = {}) => iconOf({name, kind, ...more}, names, more.has ?? all)

test('ships use the icon of their hull', () => {
  assert.equal(ship('ARG Fighter Squadron Eclipse Vanguard', 's'), 'ship_s_heavyfighter_01')
  assert.equal(ship('TEL Mineral Miner Manorina (Mineral) Sentinel', 'm', 'mine'), 'ship_m_miner_01')
  assert.equal(ship('XEN Branch 9 Destroyer K', 'xl'), 'ship_xl_destroyer_01')
  assert.equal(ship('Raven Prototype', 's', 'trade'), 'ship_s_courier_01')
})
test('unknown names fall back to size and role, and the bridge wins over a name', () => {
  assert.equal(ship('Misfit', 's'), 'ship_s_fight_01')
  assert.equal(ship('Plan K', 's', 'other'), 'ship_s_neutral_01')
  assert.equal(ship('Mako', 's', 'fight', {icon: 'ship_s_scout_01'}), 'ship_s_scout_01')
  assert.equal(iconOf({name: 'Misfit', size: 's', role: 'fight', icon: 'ship_modded'}, names, n => n !== 'ship_modded'), 'ship_s_fight_01')
})
test('factories use the icon of their product group', () => {
  for (const [name, icon] of [['ARG Microchip Factory II', 'hightech'], ['HAT Solar Power Plant II', 'energy'], ['ARG Spacefuel Factory II', 'pharmaceutical'],
    ['ARG Turret Component Factory I', 'shiptech'], ['Home', 'factory']]) assert.equal(station(name, 'factory'), 'mapob_' + icon)
  assert.equal(station('Мой завод', 'factory', {group: 'food'}), 'mapob_food')
})
test('other stations use their type, and headquarters their own frame', () => {
  assert.equal(station('ARG Argon Wharf', 'wharf'), 'mapob_wharf')
  assert.equal(station('HAT Argon Defence Platform', 'defence'), 'mapob_defensestation')
  assert.equal(station('ARG Argon Shipyard', 'shipyard', {hq: true}), 'mapob_shipyard_headquarter')
  assert.equal(station('ARG Microchip Factory I', 'factory', {hq: true, has: n => !n.endsWith('hightech_headquarter')}), 'mapob_hightech')
  assert.equal(station('Advanced Satellite', 'satellite'), 'mapob_satellite_02')
  assert.equal(iconOf({kind: 'highway'}, names, all), 'mapob_superhighway')
  assert.equal(iconOf({kind: 'wharf', name: ''}, names, () => false), null)
})
test('a name has to match whole words', () => assert.equal(known('Komako', {Mako: 'x'}), undefined))
