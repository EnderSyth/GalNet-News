// A small stand-in for the page, enough for the tests to read what a panel writes and to press its buttons.
import {chooser, kit, writer} from './table.mjs'

export function testPage(state) {
  state.picks ??= {}
  const el = (tag, cls, ...children) => {
    const names = new Set()
    const node = {tag, className: cls ?? '', children: children.flat().filter(c => c != null), dataset: {}, attributes: {},
      style: {setProperty(key, value) { this[key] = value }, removeProperty(key) { delete this[key] }},
      classList: {add: n => names.add(n), remove: n => names.delete(n), contains: n => names.has(n), toggle: (n, on) => on ? names.add(n) : names.delete(n)},
      setAttribute(key, value) { this.attributes[key] = value }, removeAttribute(key) { delete this.attributes[key] },
      append(...items) { this.children.push(...items) }, replaceChildren(...items) { this.children = items },
      contains: () => false, querySelector: () => null, querySelectorAll: () => [], scrollIntoView() { this.scrolled = true }, focus() {}}
    return node
  }
  const nodes = {}, $ = id => nodes[id] ??= el()
  const button = (cls, click, ...children) => ({...el('button', cls, ...children), click})
  const text = node => node?.children ? node.children.map(text).join(' ') : String(node ?? '')
  const all = node => node?.children ? [node, ...node.children.flatMap(all)] : []
  const hex = () => el('i')
  const draw = (tag, attributes, ...children) => Object.assign(el(tag, '', ...children), {attributes})
  const about = (key, ...texts) => texts.some(Boolean) ? el('details', 'about', ...texts.filter(Boolean)) : null
  const tools = kit({el, button, hex}), narrow = {matches: false}
  const page = {$, el, text, state, narrow, nodes: id => all($(id)), read: id => text($(id)).replace(/\s+/g, ' ').trim(), render() {},
    find: (id, test) => all($(id)).find(n => n.click && test(text(n).replace(/\s+/g, ' ').trim())),
    row: (id, key) => all($(id)).find(n => n.click && n.dataset.key === key)}
  const render = () => page.render()
  page.tools = {$, el, draw, button, hex, mix: c => c, changed: () => true, state, render, about, narrow, openAt() {}, openProfile() {},
    storyRow: (item, {detail} = {}) => el('button', 'row', item.title, detail), write: writer({$, el, about, ...tools}), ...tools, ...chooser(state, narrow, render)}
  return page
}

// Panels ask the document only which node has the focus.
export function withDocument(t) {
  globalThis.document = {activeElement: null}
  globalThis.matchMedia = () => ({matches: false})
  t.after(() => { delete globalThis.document; delete globalThis.matchMedia })
}
