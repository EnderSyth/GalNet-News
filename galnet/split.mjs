// Drag the line between two sections to resize them. Each size is a share of the parent, so it follows the window.
// The stylesheet reads it as a custom property and keeps both sides usable.
const KEY = 'galnet.layout'
const SIZES = ['side', 'three', 'chart', 'latest', 'panel']
// A pinned overlay, a phone on its side and a full window each keep their own sizes.
const flat = matchMedia('(max-width:900px) and (max-height:34rem) and (min-width:36rem)')
const narrow = matchMedia('(max-width:900px)')
const shape = () => flat.matches ? 'flat' : narrow.matches ? 'tall' : 'wide'

// On desktop the article stays on the left and the report picker sits below
// the map. On a phone the selected row expands to include the map and story.
export function placeReports($, details, columns, front) {
  const reports = $('reports'), home = narrow.matches ? $('front').parentElement : $('rests')
  if (reports.parentElement !== home) {
    // On rotation the map may still be a descendant of the selected row.
    if (reports.contains(details)) columns.append(details)
    home.append(reports)
  }
  reports.hidden = front
  $('front').hidden = narrow.matches && !front
  return $('front').hidden
}

let saved = {}
try { saved = JSON.parse(localStorage.getItem(KEY)) ?? {} } catch {}

export const share = value => Number.isFinite(value) && value > 0 && value < 100 ? value.toFixed(2) + '%' : null

function apply() {
  const sizes = saved[shape()] ?? {}
  for (const name of SIZES) {
    const value = share(sizes[name])
    if (value) document.documentElement.style.setProperty('--size-' + name, value)
    else document.documentElement.style.removeProperty('--size-' + name)
  }
}
function put(name, value) {
  saved = {...saved, [shape()]: {...saved[shape()], [name]: value}}
  apply()
}
function keep() {
  try { localStorage.setItem(KEY, JSON.stringify(saved)) } catch {}
}
// data-column names the shapes in which the two sections sit side by side.
const handles = []
const turn = handle => handle.classList.toggle('column', handle.dataset.column === shape())
apply()
for (const query of [flat, narrow]) query.addEventListener('change', () => {
  apply()
  handles.forEach(turn)
})

export function splitters(root) {
  for (const handle of root.querySelectorAll('.split')) {
    const {size, label} = handle.dataset
    const area = handle.parentElement ?? root.host
    handles.push(handle)
    turn(handle)
    const sideways = () => handle.classList.contains('column')
    const share = line => {
      const box = area.getBoundingClientRect()
      const part = sideways() ? (line - box.left) / box.width : (line - box.top) / box.height
      return 100 * (handle.hasAttribute('data-end') ? 1 - part : part)
    }
    const line = () => handle.getBoundingClientRect()[sideways() ? 'left' : 'top']
    const describe = () => {
      handle.setAttribute('aria-orientation', sideways() ? 'vertical' : 'horizontal')
      handle.setAttribute('aria-valuenow', Math.round(share(line())))
    }
    // Keep the size that fits, not the one asked for. The next drag then starts from the line on screen.
    const finish = () => {
      put(size, share(line()))
      keep()
      describe()
    }
    handle.setAttribute('role', 'separator')
    handle.setAttribute('aria-label', label)
    handle.tabIndex = 0
    handle.title = 'Drag to resize. Double-click to reset.'
    handle.onfocus = describe
    handle.onpointerdown = event => {
      if (event.button) return
      const at = e => sideways() ? e.clientX : e.clientY
      const grip = at(event) - line()
      let moved = false
      handle.setPointerCapture(event.pointerId)
      handle.classList.add('moving')
      handle.onpointermove = e => {
        moved = true
        put(size, Math.min(99, Math.max(1, share(at(e) - grip))))
      }
      handle.onlostpointercapture = () => {
        handle.onpointermove = handle.onlostpointercapture = null
        handle.classList.remove('moving')
        if (moved) finish()
      }
    }
    handle.ondblclick = () => {
      put(size, null)
      keep()
      describe()
    }
    handle.onkeydown = event => {
      if (event.key === 'Enter') return handle.ondblclick()
      const step = {ArrowLeft: -16, ArrowUp: -16, ArrowRight: 16, ArrowDown: 16}[event.key]
      if (!step) return
      event.preventDefault()
      put(size, Math.min(99, Math.max(1, share(line() + step))))
      finish()
    }
  }
}
