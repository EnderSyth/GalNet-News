// What every page is made of: tables, bars, the lists beside them and the choice of a row.
import {color, fullName} from './feed.mjs'

// Side by side, one row is always open. In a single column nothing opens by itself, and a second press closes a row.
export function chooser(state, narrow, render) {
  function picked(key, ids, first) {
    const id = state.picks[key]
    if (ids.includes(id)) return id
    if (narrow.matches) return id === '' || ids.length !== 1 ? null : ids[0]
    return ids.includes(first) ? first : ids[0] ?? null
  }
  function pick(key, id, open) {
    state.picks = {...state.picks, [key]: open && narrow.matches ? '' : id}
    render()
  }
  return {picked, pick}
}

export function kit({el, button, hex}) {
  const list = value => [value].flat(Infinity).filter(v => v != null && v !== false && v !== '')
  const who = (id, text = fullName(id)) => el('span', 'who', hex(color(id)), el('span', '', text))
  // parts: [share, color, text]. The whole track is one unit of width.
  function bar(parts, cls = '') {
    const track = el('span', ('track ' + cls).trim())
    for (const [share, tint, text] of parts) {
      if (!(share > 0)) continue
      const part = el('i')
      part.style.width = 100 * share + '%'
      part.style.background = tint
      if (text) part.title = text
      track.append(part)
    }
    return track
  }
  const meter = (text, share, tint) => el('span', 'meter', el('b', '', ...list(text)), bar([[share, tint]]))
  // Two sides of one bar. A side without a value keeps a sliver, so its color still shows.
  function duel(a, b) {
    return el('span', 'duel', ...[a, b].map(([id, n], i, both) => {
      const part = el('i')
      part.style.flex = Math.max(n, .004 * (both[0][1] + both[1][1]) || 1) + ' 1 0'
      part.style.background = color(id)
      return part
    }))
  }

  // columns: {name, width, cls, sort, sorted}. Columns with "opt" go first when room gets short. Then each row
  // turns into a card that keeps "name", "val" and "bar" and adds its note.
  // rows: {key, cells, note, open, pick, title}, or {group} for a heading.
  function table(columns, rows, cls = '') {
    // Faction names always keep enough room for the longest one.
    const widths = found => found.map(c => c.name === 'Faction' && !cls ? c.width.replace('minmax(0,', 'minmax(12.6rem,') : c.width).join(' ')
    const head = el('div', 'th', ...columns.map(c => {
      if (!c.sort) return el('span', c.cls ?? '', c.name)
      const node = button(c.cls ?? '', c.sort, c.name)
      node.dataset.key = 'sort/' + c.name
      node.setAttribute('aria-pressed', !!c.sorted)
      return node
    }))
    const node = el('div', ('t ' + cls).trim(), head, ...rows.filter(Boolean).map(row => {
      if (row.group != null) {
        if (!row.toggle) return el('h3', 'group', row.group)
        const fold = button('group', row.toggle, row.group)
        fold.dataset.key = 'group/' + row.group
        fold.setAttribute('aria-expanded', !!row.open)
        return fold
      }
      const cells = columns.map((c, i) => el('span', c.cls ?? '', ...list(typeof row.cells[i] === 'string' && c.cls === 'name' ? el('span', '', row.cells[i]) : row.cells[i])))
      if (row.note) cells.push(el('span', 'note', ...list(row.note)))
      const line = row.pick ? button('tr', row.pick, ...cells) : el('div', 'tr', ...cells)
      line.dataset.key = row.key
      if (row.title) line.title = row.title
      if (row.pick) line.setAttribute('aria-pressed', !!row.open)
      return line
    }))
    node.style.setProperty('--cols', widths(columns))
    node.style.setProperty('--mid', widths(columns.filter(c => !/\bopt\b/.test(c.cls ?? ''))))
    return node
  }

  const link = (text, action, key) => {
    const node = button('link', action, text)
    if (key) node.dataset.key = key
    return node
  }
  const links = (...items) => el('p', 'links', ...list(items.flat()))
  const section = (name, ...children) => el('section', 'part', name ? el('h2', '', ...list(name)) : null, ...list(children))
  // One line of a list in the details: a name, a bar and a figure.
  function gauge(name, share, value, tint, action, key) {
    const label = action ? link(name, action, key) : typeof name === 'string' ? el('span', '', name) : name
    return el('li', 'gauge', label, bar([[share, tint]], 'bare'), el('b', '', ...list(value)))
  }
  const rows = (...items) => el('ul', 'rows', ...list(items.flat()))
  // Two figures that run outward from the center. lead: the peak both sides share.
  function halves(peak, left, right) {
    return el('span', 'halves', ...[left, right].map(([n, tint]) => {
      const part = el('i')
      part.style.width = n > 0 ? 'max(2px,' + 100 * n / peak + '%)' : '0'
      part.style.background = tint
      return el('span', '', part)
    }))
  }
  const twin = (name, peak, [a, tint, left], [b, other, right]) =>
    el('li', 'twin', typeof name === 'string' ? el('span', '', name) : name, el('span', 'r', left), halves(peak, [a, tint], [b, other]), el('span', '', right))
  // pairs: [label, value, ...]. A pair without a value is left out.
  const facts = pairs => el('dl', 'facts', ...pairs.filter(p => p && p.slice(1).some(v => v || v === 0))
    .flatMap(([label, ...value]) => [el('dt', '', label), el('dd', '', ...list(value).map(v => typeof v === 'number' ? String(v) : v))]))
  // Figures of two sides around their name. lead: 0 or 1 for the side that does better.
  const versus = items => el('div', 'versus', ...items.flatMap(([left, label, right, lead]) => [
    el('b', lead === 0 ? 'ahead' : '', left), el('span', '', label), el('b', lead === 1 ? 'ahead' : '', right)]))
  return {list, who, bar, meter, duel, table, link, links, section, gauge, rows, halves, twin, facts, versus}
}

// Puts a page on the screen: its summary, its table and the details of the open row.
// Focus and scroll positions survive while the figures refresh.
export function writer({$, el, about, table, list}) {
  return (prefix, page, {moved, key} = {}) => {
    const parts = ['Summary', 'List', 'Top', 'Rest'].map(name => $(prefix + name)), [summary, body, top, rest] = parts
    const focused = parts.some(node => node.contains(document.activeElement)) && document.activeElement.dataset.key
    const above = body.scrollTop, aside = rest.scrollTop, open = page.rows?.find(row => row?.open)?.key ?? ''
    summary.replaceChildren(...list([page.title && (typeof page.title === 'string' ? el('h2', '', page.title) : page.title),
      ...list(page.lines).map(text => el('p', '', text)), page.scope && el('p', 'scope', page.scope),
      about(prefix + (key ?? ''), ...list(page.about)), page.extra?.length ? el('div', 'extra', ...list(page.extra)) : null]))
    const rows = list(page.rows)
    body.replaceChildren(...list([rows.length ? table(page.columns, rows) : page.none && el('p', 'empty', page.none), ...list(page.body)]))
    top.replaceChildren(...list(page.top))
    rest.replaceChildren(...list(page.rest))
    body.scrollTop = moved ? 0 : above
    rest.scrollTop = moved || rest.dataset.open !== open ? 0 : aside
    rest.dataset.open = open
    if (focused) parts.flatMap(node => [...node.querySelectorAll('[data-key]')]).find(node => node.dataset.key === focused)?.focus({preventScroll: true})
  }
}
