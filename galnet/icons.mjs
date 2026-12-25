// Which of X4's map icons stands for an object, and how it is tinted. The server decodes the artwork
// from the installed game. Without it, the map keeps its own shapes.
import {isShip} from './atlas.mjs'

const ROLE = {fight: 'fight', trade: 'trade', mine: 'mine'}
const KIND = {headquarters: 'playerhq', defence: 'defensestation', piratebase: 'piratestation', shipyard: 'shipyard', wharf: 'wharf',
  equipmentdock: 'equipmentdock', tradestation: 'tradestation', factory: 'factory', satellite: 'satellite_01', beacon: 'navbeacon',
  probe: 'resourceprobe', gate: 'jumpgate', accelerator: 'transorbital_accelerator', highway: 'superhighway'}

/** Look a name up by its longest known ending: ARG Fighter Squadron Nova Vanguard is a Nova Vanguard. */
export function known(name, table, fits = () => true) {
  const words = (name ?? '').replace(/ [IVXL]+$/, '').split(' ')
  for (let from = 0; from < words.length; from++) {
    const icon = table[words.slice(from).join(' ')]
    if (icon && fits(icon)) return icon
  }
  // A special edition keeps the model in front, as in Raven Prototype.
  for (let to = words.length - 1; to > 0; to--) {
    const icon = table[words.slice(0, to).join(' ')]
    if (icon && fits(icon)) return icon
  }
}

/** The icon for an object, or null when the game has none. The bridge's own reading always wins. */
export function iconOf(item, names, has) {
  const first = (...choices) => choices.find(name => name && has(name)) ?? null
  if (isShip(item)) return first(item.icon, known(item.name, names.ships, icon => icon.startsWith('ship_' + item.size + '_')),
    'ship_' + item.size + '_' + (ROLE[item.role] ?? 'neutral') + '_01')
  const plain = first(item.icon, item.kind === 'factory' && (names.groups[item.group] ?? known(item.name, names.stations)),
    item.kind === 'satellite' && /advanced/i.test(item.name) && 'mapob_satellite_02', 'mapob_' + KIND[item.kind])
  return item.hq ? first(plain + '_headquarter', plain) : plain
}

/** Load the artwork, or null when the server cannot read the game. */
export async function loadIcons() {
  try {
    const picture = new Image()
    picture.src = '/icons.png'
    const [index, names] = await Promise.all([...['/icons.json', '/iconnames.json'].map(async path => {
      const response = await fetch(path)
      if (!response.ok) throw Error(path)
      return response.json()
    }), picture.decode()])
    const {side, icons} = index, has = name => Object.hasOwn(icons, name), cache = new Map()
    /** One icon at a pixel size, with its white parts in the given color and its black outline kept. */
    const tinted = (name, color, pixels) => {
      const key = name + color + pixels
      let tile = cache.get(key)
      if (tile) return tile
      if (cache.size > 600) cache.clear()
      tile = document.createElement('canvas')
      tile.width = tile.height = pixels
      const pen = tile.getContext('2d'), [x, y] = icons[name]
      const stamp = () => pen.drawImage(picture, x, y, side, side, 0, 0, pixels, pixels)
      pen.imageSmoothingQuality = 'high'
      pen.fillRect(0, 0, pixels, pixels)
      stamp()
      pen.globalCompositeOperation = 'multiply'
      pen.fillStyle = color
      pen.fillRect(0, 0, pixels, pixels)
      pen.globalCompositeOperation = 'destination-in'
      stamp()
      cache.set(key, tile)
      return tile
    }
    return {of: item => iconOf(item, names, has), tinted}
  } catch {
    return null
  }
}
