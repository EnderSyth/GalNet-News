import {demo, blocs, relations, clock, edition, validFrame, articleNote, exactFigures, plain, color, fullName, shortName,
  kind, storyColor, sectorsOf, nearbyReports, involved, worth, figure, stance, relationSummary, span, lossSummary, lossStories, lossSegments,
  footing, footingSummary, toll, belligerents, compact, amount, withoutIntel, performanceNote, coverage, sectorTally} from './feed.mjs'
import {splitters} from './split.mjs'

const $ = id => document.getElementById(id)
// Both URLs start this module. Fetch the other layout once, keeping each view's
// DOM, scroll positions and handlers alive for the lifetime of the tab.
async function layout(path, id) {
  if ($(id)) return $(id)
  const response = await fetch(path, {signal: AbortSignal.timeout(5000)})
  if (!response.ok) throw Error('Cannot load ' + path)
  const page = new DOMParser().parseFromString(await response.text(), 'text/html')
  const node = page.getElementById(id)
  if (!node) throw Error('Missing ' + id)
  return node
}
const newsView = await layout('/', 'newsView')
newsView.hidden = location.pathname === '/map'
if (newsView.ownerDocument !== document) document.body.append(newsView)
splitters(newsView)
const mapView = document.createElement('div')
mapView.id = 'mapView'
mapView.hidden = true
document.body.append(mapView)
const mapRoot = mapView.attachShadow({mode: 'open'})
let fullMap, loadingMap, lastMapPath, lastContext, newsScroll = 0
function loadMap() {
  return loadingMap ??= (async () => {
    const template = await layout('/map', 'mapLayout')
    mapRoot.replaceChildren(template.content.cloneNode(true))
    splitters(mapRoot)
    fullMap = await import('./map.mjs')
    return fullMap
  })().catch(error => { loadingMap = null; throw error })
}
function el(tag, cls, ...children) {
  const node = document.createElement(tag)
  if (cls) node.className = cls
  node.append(...children.filter(child => child != null))
  return node
}
function button(cls, action, ...children) {
  const node = el('button', cls, ...children)
  node.onclick = action
  return node
}
// Explanations wait behind a small button. It stays open while the figures around it refresh.
const explained = new Set()
function about(key, ...texts) {
  const lines = texts.filter(Boolean)
  if (!lines.length) return null
  const mark = el('summary', '', 'i')
  mark.title = 'About these figures'
  mark.setAttribute('aria-label', mark.title)
  mark.dataset.about = key
  const node = el('details', 'about', mark, ...lines.map(text => el('p', '', text)))
  node.open = explained.has(key)
  node.ontoggle = () => node.open ? explained.add(key) : explained.delete(key)
  if (document.activeElement?.dataset.about === key) queueMicrotask(() => mark.focus({preventScroll: true}))
  return node
}
function draw(tag, attributes, ...children) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag)
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value)
  node.append(...children)
  return node
}

let data = demo
let galaxy = null
// A null id follows the top story. An open mission replaces the story, not the list.
const state = {channel: '', view: 'front', hours: '2', sector: '', id: null, mission: false, layer: 'reports',
  tab: 'relations', faction: null, sides: [], metric: 'credits', split: 'sector', lossSector: '', expanded: null, exchange: false,
  riskView: 'sector', riskRank: 'risk', riskSector: '', planView: 'operations', planSector: '',
  views: {strength: 'fleets', supply: 'stations'}, pageSector: '', pageRank: 'short', openWar: '',
  // What narrows Opportunities, and whether its menus are open.
  trade: {search: '', ware: '', owner: '', credits: 0, units: 0, calm: false}, menus: false,
  // The directory and the profiles cover the page below. The trail leads back through them.
  directory: false, search: '', profile: null, trail: []}
const NO_TRADE = state.trade
const overlaid = () => !!state.profile || state.directory
const LAYERS = {reports: 'Reports', strength: 'Strength', wars: 'Wars', territory: 'Territory', losses: 'Losses', plans: 'Invasions',
  economies: 'Economies', supply: 'Opportunities', trade: 'Trade risk', empire: 'My Empire'}
const CHAPTERS = {Reports: ['reports'], Combat: ['strength', 'wars', 'territory', 'losses', 'plans'], Trade: ['economies', 'supply', 'trade', 'empire']}
const chapterOf = layer => Object.keys(CHAPTERS).find(name => CHAPTERS[name].includes(layer))
// Each section reopens on the page last read in it.
const lastPage = Object.fromEntries(Object.entries(CHAPTERS).map(([name, [first]]) => [name, first]))
// Every layer but the reports has a panel of its own, with a sector filter.
const PAGES = ['strength', 'wars', 'territory', 'economies', 'supply']
const PANELS = {losses: 'lossSector', trade: 'riskSector', empire: 'riskSector', plans: 'planSector',
  ...Object.fromEntries(PAGES.map(page => [page, 'pageSector']))}
// A rotating headline alone shouldn't move the camera on return.
function newsContext() {
  return JSON.stringify([state.layer, state[PANELS[state.layer]], state.sector, state.channel, state.id])
}
let risk = null, invasions = null, pages = null
let lossReturn = null, lossScroll = null
let hover = null, wireIndex = 0
// The story whose war footing should open once it has loaded.
let opening = null
let secret = false
try { secret = localStorage.getItem('galnet.hideIntel') === '1' } catch {}

const title = id => Object.hasOwn(blocs, id) ? shortName(id) : fullName(id)
const placeName = place => place.profile ? title(place.profile) : place.directory ? 'Factions' : LAYERS[place.layer]
const SCROLLERS = ['lossChart', 'lossStories', 'riskList', 'planList', 'pageList', 'losses', 'risk', 'plans', 'page']
const scrolled = () => Object.fromEntries(SCROLLERS.map(id => [id, $(id).scrollTop]))
function scrollBack() {
  for (const [id, top] of Object.entries(lossScroll)) $(id).scrollTop = top
  lossScroll = null
}
function change(next) {
  if (state.layer === 'reports' && next.id == null) lossReturn = null
  if (next.channel !== undefined && next.channel !== state.channel) {
    if (state.tab === 'relations') state.faction = null
    // The channel already names an operator.
    state.trade = {...state.trade, owner: ''}
  }
  if (overlaid()) state.trail = []
  Object.assign(state, {mission: false, id: null, profile: null, directory: false}, next)
  if (data === demo) return render()
  drawMap()
  refresh()
}
const pickSector = (name, id = null) => change({sector: name, id, channel: ''})
function openStory(id, next) {
  opening = id
  if (PANELS[state.layer] || overlaid()) {
    lossReturn = {state: {...state}, top: scrolled()}
    Object.assign(state, {layer: 'reports', profile: null, directory: false, trail: []})
    if (matchMedia('(max-width:900px)').matches) $('tools').closest('.news').scrollIntoView()
  }
  if (next) return change({...next, id})
  Object.assign(state, {id, mission: false})
  render()
}
const openAt = (name, id) => openStory(id, name && galaxy?.byName.has(name) ? {sector: name, channel: ''} : {view: 'all', sector: '', channel: ''})

/* ---------- News ---------- */

const OUTLINE = '#6b7f97'
const marks = {stock: '#e9eef5', incoming: '#7f93aa', missing: null, mixed: '#8196ad'}
const paint = id => id === null ? null : Object.hasOwn(marks, id) ? marks[id] : color(id)
function hex(fill, outline = false) {
  return draw('svg', {viewBox: '0 0 14 16', 'aria-hidden': 'true'}, draw('path', {
    d: 'M7 1 13 4.500v7L7 15 1 11.500v-7z', fill: outline ? 'none' : fill ?? 'none', stroke: fill ?? OUTLINE, 'stroke-width': outline ? 1.6 : 1}))
}

function drawFigure(item) {
  const shown = figure(item)
  if (!shown) return []
  if (shown.sides) return [el('ul', 'tally', ...shown.sides.map(side => {
    const bar = el('span', 'bar', ...[[side.lost, ''], [side.hit, 'outline']].filter(([n]) => n).map(([n, cls]) => {
      const part = el('i', cls)
      part.style.width = 100 * n / shown.peak + '%'
      part.style.setProperty('--faction', paint(side.id) ?? OUTLINE)
      return part
    }))
    bar.setAttribute('aria-hidden', 'true')
    const value = el('span', 'worth', side.value)
    if (side.title) value.title = side.title
    return el('li', '', el('span', 'tallyName', hex(paint(side.id)), side.name), value, bar, el('span', 'tallyText', side.text))
  }))]
  const parts = []
  if (shown.units) {
    const marks = el('div', 'units', ...shown.units.flatMap(u => Array.from({length: u.n}, () => hex(paint(u.id), u.outline))))
    if (marks.childElementCount > 40) marks.classList.add('many')
    marks.setAttribute('aria-hidden', 'true')
    parts.push(marks)
  } else {
    const bar = el('div', 'bar', ...shown.bar.map(b => {
      const part = el('span', b.outline ? 'outline' : '')
      part.style.flex = b.n + ' 1 4px'
      if (paint(b.id)) part.style.setProperty('--faction', paint(b.id))
      return part
    }))
    bar.setAttribute('aria-hidden', 'true')
    parts.push(bar)
  }
  parts.push(el('ul', 'legend', ...shown.legend.map(row => {
    const value = el('span', '', row.value)
    if (row.title) value.title = row.title
    return el('li', '', hex(paint(row.id), row.outline), el('span', '', row.text), value)
  })))
  return parts
}

function reportLocation(item) {
  return item.location === 'GalNet' ? 'GalNet News' : item.location
}

function drawLead(item) {
  let original = false
  function show() {
    const copy = original ? item.original : item
    const meta = el('p', item.mission ? 'meta mission' : 'meta', el('b', '', item.label ?? kind(item)),
      el('span', '', item.where ?? reportLocation(item) ?? ''))
    if (Number.isFinite(item.time)) meta.append(el('time', '', clock(item.time)))
    const title = el('h2', copy.title.length > 75 ? 'long' : '', copy.title)
    const period = coverage(item)
    const heading = el('div', 'headline', meta, item.stake ? el('p', 'stake', item.stake) : null, title, period ? el('p', 'period', period) : null)
    if (item.tag) heading.style.setProperty('--story', storyColor(item))
    const byline = el('p', 'byline')
    const source = item.source || (!item.status ? '' : item.original && !original ? 'AI rewrite'
      : item.status === 'failed' ? 'Original. The AI rewrite was unavailable.' : item.original ? 'Original' : '')
    if (source) byline.append(source)
    if (item.original) byline.append(button('link', () => { original = !original; show() }, original ? 'Read AI rewrite' : 'Read original'))
    const reward = item.reward ? [el('p', 'copy', 'Reward: ' + item.reward)] : []
    const back = item.mission ? [button('link', () => { state.mission = false; render() }, 'Back to the news')] : []
    $('lead').replaceChildren(heading, el('p', 'copy', copy.body), ...drawTimeline(item), ...reward,
      ...(item.tag ? drawFigure(item) : []), ...drawNotes(item), ...drawDispatches(item), ...drawThread(item), ...drawParties(item), ...(byline.childNodes.length ? [byline] : []), ...back)
  }
  show()
  $('lead').scrollTop = 0
}

function drawTimeline(item) {
  const steps = (item.facts?.timeline ?? []).filter(s => Number.isFinite(s?.time) && s.text)
  return steps.length ? [el('ol', 'timeline', ...steps.map(s => el('li', '', el('time', '', clock(s.time)), el('span', '', s.text))))] : []
}

// Supporting figures stay out of the story but within reach.
function drawNotes(item) {
  if (!item.notes?.length) return []
  const node = el('details', 'notes', el('summary', '', 'Figures and evidence'), el('ul', '', ...item.notes.map(n => el('li', '', n))))
  node.dataset.report = 'notes-' + item.id
  return [node]
}

function drawDispatches(item) {
  if (!item.dispatches?.length) return []
  return [el('section', 'dispatches', el('h3', '', item.tag === 'Contest' ? 'Reports in this story' : item.tag === 'Intel' ? 'Earlier attempts' : 'Battle reports included in these totals'),
    ...item.dispatches.map(d => {
      const node = el('details', '', el('summary', '', clock(d.time) + ' · ' + d.title),
        el('p', 'copy', d.body), ...drawFigure(d), ...drawNotes(d))
      node.dataset.report = d.id
      return node
    }))]
}

function drawParties(item) {
  const ids = item.tag && !item.mission ? involved(item) : []
  return ids.length ? [el('div', 'parties', ...ids.map(id => {
    const node = button('', () => openProfile(id), hex(color(id)), fullName(id))
    node.title = 'Open the profile of ' + fullName(id)
    return node
  }))] : []
}

function drawThread(item) {
  const earlier = item.thread ?? []
  if (!earlier.length) return []
  return [el('div', 'thread', el('h3', '', 'Related reports'), ...earlier.map(e =>
    button('', () => openAt(plain(e.location), e.id), el('time', '', clock(e.time)), el('span', '', e.title))))]
}

function storyRow(item, {title = item.title, detail = reportLocation(item), action, marks = [], stake, value} = {}) {
  const where = el('span', 'where', el('span', 'storyKind', kind(item)),
    detail ? el('span', 'storyDetail', ' · ' + detail) : null)
  const extras = stake || value ? el('span', 'storyExtras', stake, value) : null
  const row = button('row', action ?? (() => openAt(plain(item.location), item.id)),
    el('span', 'title', title), el('span', 'facts', el('time', '', clock(item.time)), ...marks, where, extras))
  row.style.setProperty('--story', storyColor(item))
  return row
}

function drawRow(item, picked, nearby) {
  const where = sectorsOf(item).find(name => galaxy?.byName.has(name))
  const value = el('span', 'worth', worth(item))
  value.title = [articleNote(item), exactFigures(item)].filter(Boolean).join('\n')
  const stake = item.stake && el('span', 'stake', item.stake.length > 14 ? 'Local interest' : item.stake)
  if (stake) stake.title = item.stake
  const row = storyRow(item, {action: () => nearby ? openAt(where, item.id) : openStory(item.id),
    marks: involved(item).map(id => hex(color(id))), stake: stake || null, value: value.textContent ? value : null})
  row.setAttribute('aria-pressed', picked)
  return row
}

function current() {
  const news = data.news.filter(item => (!state.channel || item.channels.includes(state.channel)) &&
    (!state.sector || sectorsOf(item).includes(state.sector)))
  if (!state.sector || news.length) return {news, lead: news.find(item => item.id === state.id) ?? news[0] ?? {
    label: 'GalNet News', where: '', title: 'Nothing to report', body: 'No reports match in ' + span(state.hours) + '. Try All reports or a longer time range.'}}
  const near = nearbyReports(data.news, state.sector, galaxy?.byName)
  return {news: near ?? [], nearby: near !== null, lead: {label: 'Sector', where: ownerName(state.sector), title: state.sector,
    body: 'No reports from this sector in ' + span(state.hours) + '.' + (near?.length ? ' The closest reports are listed below.' : '')}}
}

const seen = {}
// Rebuilding only what changed keeps focus, scroll position and hover during polling.
function changed(part, value) {
  const key = JSON.stringify(value)
  if (seen[part] === key) return false
  seen[part] = key
  return true
}

function render() {
  const {news, lead, nearby} = current()
  const dispatch = opening !== null && lead.dispatches?.find(d => d.id === opening)
  if (opening !== null && (lead.id === opening || dispatch)) {
    opening = null
    // A story about a war brings up the footing of the factions in it.
    state.sides = belligerents(dispatch || lead, data.war)
    Object.assign(state, {tab: state.sides.length ? 'war' : 'relations', faction: state.sides[0] ?? null})
  }
  const mission = state.mission && data.missions.find(m => m.tag.startsWith('Active'))
  const shown = mission ? {...mission, tag: '', label: mission.tag, mission: true} : lead
  if (changed('lead', shown)) {
    const reader = $('lead')
    const same = shown.id != null && reader.dataset.report === String(shown.id)
    const top = reader.scrollTop
    const open = new Set([...reader.querySelectorAll('details[open]')].map(d => d.dataset.report))
    drawLead(shown)
    reader.dataset.report = shown.id ?? ''
    if (same) {
      for (const d of reader.querySelectorAll('details')) d.open = open.has(d.dataset.report)
      reader.scrollTop = top
    }
  }
  if (dispatch && !mission) {
    const reader = $('lead')
    const target = [...reader.querySelectorAll('details')].find(d => d.dataset.report === String(dispatch.id))
    if (target) {
      target.open = true
      reader.scrollTop += target.getBoundingClientRect().top - reader.getBoundingClientRect().top - 12
    }
  }
  const picked = mission ? null : lead.id
  if (changed('list', [news, picked, nearby, state.sector, !!galaxy])) {
    const focus = document.activeElement?.closest?.('.row') ? [...$('list').children].indexOf(document.activeElement) : -1
    const rows = news.map(item => drawRow(item, item.id !== undefined ? item.id === picked : item === lead, nearby))
    $('list').replaceChildren(...rows)
    if (!rows.length) $('list').append(el('p', '', nearby ? 'No reports from nearby sectors either.' : 'No reports to list.'))
    if (focus >= 0) $('list').children[Math.min(focus, rows.length - 1)]?.focus({preventScroll: true})
  }
  const over = overlaid(), layer = over ? '' : state.layer
  const panel = over || PANELS[layer], losses = layer === 'losses', trade = ['trade', 'empire'].includes(layer), planned = layer === 'plans'
  const page = over || PAGES.includes(layer)
  $('views').hidden = panel || !!state.sector
  $('sector').hidden = panel || !state.sector
  $('lead').hidden = $('list').hidden = !!panel
  $('page').hidden = !page
  $('risk').hidden = !trade
  $('losses').hidden = !losses
  $('plans').hidden = !planned
  $('returnLosses').hidden = !lossReturn || panel
  if (lossReturn) $('returnLosses').textContent = 'Back to ' + placeName(lossReturn.state)
  $('stepBack').hidden = !state.trail.length
  if (state.trail.length) $('stepBack').textContent = 'Back to ' + placeName(state.trail.at(-1).state)
  $('directory').setAttribute('aria-pressed', state.directory && !state.profile)
  if (page) {
    $('page').setAttribute('aria-label', state.profile ? 'Faction profile' : over ? 'Factions' : LAYERS[layer])
    if (pages) {
      if (pages.draw(data) && lossScroll) scrollBack()
    } else if (changed('page', 'missing')) $('pageSummary').replaceChildren(el('p', '', 'Restart the GalNet News server to load this page.'))
  }
  if (losses) drawLosses()
  if (trade && risk) {
    risk.draw(data)
    if (data.risk && lossScroll) scrollBack()
  }
  if (planned && invasions) {
    invasions.draw(data)
    if (data.invasions && lossScroll) scrollBack()
  }
  $('sector').textContent = nearby ? 'Closest reports' : 'All reports here'
  drawFilters()
  for (const node of $('views').children) node.setAttribute('aria-pressed', node.dataset.view === state.view)
  $('intel').hidden = !sensitive()
  $('intel').textContent = secret ? 'Show intelligence' : 'Hide intelligence'
  drawChannels()
  drawTabs()
  drawMap()
  drawRelations()
  drawYou()
  drawWire()
  $('time').textContent = clock(data.time)
  $('edition').textContent = data.nextEdition ? 'Next edition ' + clock(data.nextEdition) : ''
  $('edition').title = data.ai ? 'Local AI editing is on' : ''
}

for (const [view, label, rest] of [['front', 'Front', ' page'], ['major', 'Major'], ['all', 'All', ' reports']]) {
  // Narrow columns drop the second word.
  const node = button('', () => change({view}), label, rest && el('span', 'rest', rest))
  node.dataset.view = view
  $('views').append(node)
}
// Whatever narrows the page, in one place. Each filter can be removed on its own.
function activeFilters() {
  if (overlaid()) return []
  const {layer} = state, panel = PANELS[layer], sector = state[panel ?? 'sector']
  const faction = layer === 'plans' ? chosen() : layer === 'supply' ? operator() : state.channel
  const narrow = (key, text) => layer === 'supply' && state.trade[key] && {text, without: {}, clear: () => { state.trade = {...state.trade, [key]: NO_TRADE[key]}; render() }}
  const everyone = {channel: '', faction: null, sides: [], expanded: null}
  const local = {losses: filterLosses, trade: risk?.filter, empire: risk?.filter, plans: invasions?.filter}[layer] ?? pages?.filter
  return [
    faction && {text: title(faction), id: faction, without: everyone, clear: () => layer === 'supply' ? pickOperator('') : change(everyone)},
    sector && {text: sector, without: {[panel ?? 'sector']: ''}, clear: () => panel ? local(sector) : change({sector: ''})},
    narrow('ware', pages?.ware(state.trade.ware)),
    narrow('search', '“' + state.trade.search + '”'),
    narrow('credits', 'At least ' + compact(state.trade.credits)),
    narrow('units', 'At least ' + state.trade.units.toLocaleString('en-US') + ' units'),
    narrow('calm', 'No riskier than average')
  ].filter(Boolean)
}
function drawFilters() {
  const active = activeFilters(), bar = $('filters')
  bar.hidden = !active.length
  if (!changed('filters', [state.layer, active.map(f => f.text)])) return
  const held = bar.contains(document.activeElement)
  const chips = active.map(({text, id, clear}) => {
    const node = button('chip', clear, id ? hex(color(id)) : null, el('span', '', text), el('b', '', '×'))
    node.title = 'Remove this filter'
    node.setAttribute('aria-label', text + '. Remove this filter')
    return node
  })
  if (active[0]?.id) {
    const more = button('link', () => openProfile(activeFilters()[0].id), 'Profile')
    more.title = 'Open the profile of ' + fullName(active[0].id)
    chips.push(more)
  }
  if (active.length > 1) chips.push(button('link', () => {
    if (state.layer === 'supply') state.trade = NO_TRADE
    change(Object.assign({}, ...activeFilters().map(f => f.without)))
    render()
  }, 'Clear all'))
  bar.replaceChildren(...chips)
  if (held) (chips[0] ?? $('chapters').firstChild).focus({preventScroll: true})
}
$('hours').onchange = () => {
  state.hours = $('hours').value
  refresh()
}
// Any faction can run a station, but only the major ones are channels.
const operator = () => state.trade.owner || state.channel
function pickOperator(id) {
  const channel = data.factions.some(f => f.id === id) ? id : ''
  change({channel, faction: null, sides: [], expanded: null})
  state.trade = {...state.trade, owner: channel ? '' : id}
  render()
}

function drawChannels() {
  const rows = [...data.factions].sort((a, b) => b.sectors - a.sectors)
  const held = rows.reduce((n, r) => n + r.sectors, 0), all = sectorTally(data.owners, held)
  if (!changed('channels', [rows.map(r => [r.id, r.sectors]), all, state.channel])) return
  const entry = (id, code, name, sectors, tint) => {
    const node = button('', () => change({channel: state.channel === id ? '' : id, sector: '', faction: null, sides: [], expanded: null}),
      el('span', '', el('b', '', code), el('small', '', String(sectors))), el('i'))
    node.style.flex = id ? sectors + ' 0 2.900rem' : '0 0 4rem'
    node.style.setProperty('--faction', tint)
    node.setAttribute('aria-pressed', state.channel === id)
    node.title = id ? name + ', ' + sectors + (sectors === 1 ? ' sector' : ' sectors') : all.text
    return node
  }
  const focus = [...$('channels').children].indexOf(document.activeElement)
  $('channels').className = state.channel ? 'filtered' : ''
  $('channels').replaceChildren(entry('', 'All', 'All channels', all.total, '#e9eef5'),
    ...rows.map(r => entry(r.id, blocs[r.id][0], blocs[r.id][1], r.sectors, blocs[r.id][2])))
  if (focus >= 0) $('channels').children[focus]?.focus()
}

$('channels').addEventListener('wheel', event => {
  const bar = $('channels')
  if (bar.scrollWidth <= bar.clientWidth || Math.abs(event.deltaX) > Math.abs(event.deltaY)) return
  event.preventDefault()
  bar.scrollLeft += event.deltaY
}, {passive: false})

/* ---------- Losses ---------- */

let ledger = null
// Go back to the panel or profile a story was opened from, just as it was.
function goBack() {
  Object.assign(state, lossReturn.state)
  $('hours').value = state.hours
  $('split').value = state.split
  $('riskRank').value = state.riskRank
  lossScroll = lossReturn.top
  lossReturn = opening = null
  reload()
}
function reload() {
  if (PANELS[state.layer]) lastPage[chapterOf(state.layer)] = state.layer
  render()
  if (data !== demo) refresh()
}
function selectLayer(layer) {
  if (state.layer === layer && !overlaid()) return
  if (lossReturn?.state.layer === layer && !lossReturn.state.profile && !lossReturn.state.directory) return goBack()
  if (PANELS[layer] && state.layer !== layer) state[PANELS[layer]] = PANELS[state.layer] ? state[PANELS[state.layer]] : state.sector
  Object.assign(state, {layer, profile: null, directory: false, trail: []})
  lossScroll = null
  reload()
}
// Go somewhere that has a way back: a profile, the directory, or a page opened from one of them.
function visit(next) {
  state.trail = [...state.trail, {state: {...state}, top: scrolled(), lossReturn}]
  Object.assign(state, {mission: false, profile: null, directory: false}, next)
  lossReturn = lossScroll = null
  reload()
  if (matchMedia('(max-width:900px)').matches) $('sections').scrollIntoView({block: 'nearest'})
}
function stepBack() {
  const last = state.trail.at(-1)
  if (!last) return
  // The time range belongs to the whole page.
  Object.assign(state, last.state, {hours: state.hours})
  lossScroll = last.top
  lossReturn = last.lossReturn
  reload()
}
function openProfile(id) {
  if (id && state.profile !== id) visit({profile: id})
}
$('directory').onclick = () => {
  if (state.directory && !state.profile) return stepBack()
  visit({directory: true, search: ''})
  // On a phone, the keyboard would cover the list.
  if (pointer.matches) $('pageSearch').focus({preventScroll: true})
}
$('returnLosses').onclick = goBack
$('stepBack').onclick = stepBack
$('relationProfile').onclick = () => openProfile(relationFocus())
for (const [exchange, label] of [[false, 'Losses'], [true, 'Exchange']]) {
  const node = button('', () => { state.exchange = exchange; render() }, label)
  node.dataset.mode = exchange ? 'exchange' : 'losses'
  $('lossMode').append(node)
}
for (const [metric, label] of [['credits', 'Value'], ['count', 'Count']]) {
  const node = button('', () => { state.metric = metric; render() }, label)
  node.dataset.metric = metric
  $('metrics').append(node)
}
$('split').onchange = () => { state.split = $('split').value; render() }

function filterLosses(name) {
  state.lossSector = state.lossSector === name ? '' : name
  render()
  if (matchMedia('(max-width:900px)').matches) $('tools').scrollIntoView()
}
const lossLabel = row => state.metric === 'count' ? row.count.toLocaleString('en-US') : amount(row)
const lossDetail = row => !row.count ? 'none recorded' : toll(row) + ' · ' + (row.credits ?
  (row.unpriced ? 'at least ' : '') + row.credits.toLocaleString('en-US') + ' Cr' : 'value unknown')
const partName = id => state.split === 'sector' ? id : state.split === 'attacker' ? fullName(id)
  : ({station: 'Station', unknown: 'Unknown class', s: 'S', m: 'M', l: 'L', xl: 'XL'})[id] ?? id

function lossRow(row, peak) {
  const {id, parts} = row
  const open = state.expanded === id || !!state.channel && state.expanded === null
  const shade = i => mix(color(id), [1, .73, .48][i] ?? .32)
  const track = el('span', 'lossTrack')
  for (const [i, part] of lossSegments(parts, state.metric).entries()) {
    const segment = el('i')
    segment.style.width = 100 * part[state.metric] / peak + '%'
    segment.style.background = shade(i)
    segment.title = (part.other ? 'Other (' + part.other + ')' : partName(part.id)) + ' · ' + lossDetail(part)
    track.append(segment)
  }
  const toggle = button(state.exchange ? 'lossRow exchange' : 'lossRow', () => {
    state.expanded = open ? '' : id
    render()
  }, el('span', 'lossName', hex(color(id)), id === 'player' ? 'You' : shortName(id)))
  if (state.exchange) {
    const half = (side, left) => {
      const fill = el('i')
      fill.style.width = 100 * side[state.metric] / peak + '%'
      fill.style.background = left ? mix(color(id), .68) : color(id)
      return el('span', left ? 'half left' : 'half', fill)
    }
    toggle.append(el('span', 'exchangeBars', el('span', '', lossLabel(row)), half(row, true),
      half(row.destroyed, false), el('span', '', lossLabel(row.destroyed))))
  } else toggle.append(track, el('span', 'lossAmount', lossLabel(row)))
  toggle.title = fullName(id) + ' · Lost ' + lossDetail(row) + ' · Destroyed ' + lossDetail(row.destroyed)
  toggle.dataset.key = id
  toggle.setAttribute('aria-expanded', open)
  toggle.setAttribute('aria-label', toggle.title)
  const node = el('div', 'lossEntry', toggle)
  if (!open) return node
  const about = button('link', () => openProfile(id), 'Profile')
  about.title = 'Open the profile of ' + fullName(id)
  const detail = el('div', 'lossParts', about, el('p', '', row.count ? 'Lost ' + toll(row) + ' · ' + amount(row) : 'No recorded losses'),
    el('p', '', row.destroyed.count ? 'Destroyed ' + toll(row.destroyed) + ' · ' + amount(row.destroyed) : 'No confirmed kills'))
  if (state.exchange) {
    const priced = !row.unpriced && !row.destroyed.unpriced
    const balance = row.destroyed[state.metric] - row[state.metric]
    const magnitude = state.metric === 'credits' ? compact(Math.abs(balance)) : Math.abs(balance) + (Math.abs(balance) === 1 ? ' asset' : ' assets')
    detail.append(el('p', '', state.metric === 'credits' && !priced ? 'Incomplete valuations' :
      !balance ? 'Equal exchange' : (balance > 0 ? 'Destroyed ' : 'Lost ') + magnitude + ' more than ' + (balance > 0 ? 'lost' : 'destroyed')))
  }
  for (const [i, part] of (state.exchange ? [] : parts).entries()) {
    const link = state.split === 'sector' && galaxy?.byName.has(part.id)
    const line = link ? button('lossPart', () => filterLosses(part.id)) : el('div', 'lossPart')
    if (link) line.dataset.key = id + '/' + part.id
    line.append(hex(shade(i)), el('span', '', partName(part.id)), el('span', '', lossLabel(part)))
    line.title = lossDetail(part)
    detail.append(line)
  }
  node.append(detail)
  return node
}

function drawLosses() {
  for (const node of $('metrics').children) node.setAttribute('aria-pressed', node.dataset.metric === state.metric)
  const {channel, lossSector, metric, split, expanded, exchange} = state
  for (const node of $('lossMode').children) node.setAttribute('aria-pressed', (node.dataset.mode === 'exchange') === exchange)
  $('split').hidden = exchange
  $('lossGuide').textContent = exchange ? '← Lost   /   Destroyed →' : 'Top 3 + Other'
  const groups = data.war?.losses
  const since = data.war?.since
  const partial = Number.isFinite(since) && since > data.time - Number(data.hours) * 3600
  if (changed('losses', [data.run, data.hours, since, partial, groups, channel, lossSector, metric, split, expanded, exchange, !!galaxy])) {
    ledger = lossSummary(groups ?? [], state)
    const {rows, peak, total, roles, largest, contested} = ledger
    const summary = $('lossSummary'), chart = $('lossChart')
    const focused = chart.contains(document.activeElement) && document.activeElement.dataset.key
    const more = about('losses', 'Values are estimates at average prices. ≥ means that some losses have no known price.',
      exchange ? 'Left is what a faction lost. Right is what it destroyed.' : 'Bars show the three largest parts and the rest. Select a faction for all of them.',
      partial && 'The first loss on record is from ' + clock(since) + '. Anything earlier is unknown.')
    summary.replaceChildren(partial ? el('div', 'lossScope', 'Records start ' + clock(since)) : '')
    if (total.count) {
      const sum = el('h3', '', total.credits ? (total.unpriced ? 'At least ' : '') + compact(total.credits) : 'Value unknown')
      sum.title = lossDetail(total)
      summary.append(sum, el('p', '', toll(total) + ' destroyed' + (total.unpriced ? ' · ' + total.unpriced + ' unpriced' : '')))
      if (total.ships) summary.append(el('p', 'lossRoles', roles.military + ' military · ' + roles.civilian + ' civilian' +
        (roles.unknown ? ' · ' + roles.unknown + ' unclassified' : '')))
      if (largest) {
        const name = largest.model || (largest.hull === 'unknown' ? 'Ship' : largest.hull.toUpperCase() + ' ship')
        const line = el('div', 'lossFact', el('span', '', 'Costliest ship'), hex(color(largest.owner)),
          el('b', '', name), el('span', '', compact(largest.credits)))
        line.title = [fullName(largest.owner), name, largest.code, largest.sector,
          largest.credits.toLocaleString('en-US') + ' Cr'].join(' · ')
        summary.append(line)
      }
      if (!lossSector && contested && galaxy?.byName.has(contested.id)) {
        const line = button('lossFact', () => filterLosses(contested.id), el('span', '', 'Most contested'),
          el('b', '', contested.id), el('span', '', contested.count + (contested.count === 1 ? ' loss' : ' losses')))
        line.title = 'Most losses to identified opponents · ' + lossDetail(contested)
        summary.append(line)
      }
    }
    summary.append(more)
    chart.replaceChildren(...rows.map(row => lossRow(row, peak)))
    if (!rows.length) chart.append(el('p', 'lossEmpty', !groups && data !== demo ? 'Waiting for loss data…' :
      'No recorded losses here in ' + span(state.hours) + '.'))
    if (focused) [...chart.querySelectorAll('button')].find(b => b.dataset.key === focused)?.focus({preventScroll: true})
  }
  const stories = lossStories(secret ? withoutIntel(data.lossReports ?? []) : data.lossReports ?? [], channel, lossSector)
  if (changed('lossStories', [stories, channel, lossSector])) drawLossStories(stories, channel, lossSector)
  if (groups && lossScroll) scrollBack()
}

function drawLossStories(stories, channel, lossSector) {
  $('lossHead').textContent = channel ? 'Top reports by ' + shortName(channel) + ' losses' : 'Top reports by value lost'
  const links = stories.map(item => {
    const value = el('span', 'worth', amount(item))
    value.title = [lossSector, channel && fullName(channel), item.credits.toLocaleString('en-US') + ' Cr'].filter(Boolean).join(' · ')
    const label = channel ? blocs[channel][0] + ' lost' : lossSector ? 'Sector losses' : 'Combined losses'
    const sides = Object.keys(item.facts.sides ?? {})
    // War headlines may quote just one side while this list ranks both.
    const sectors = Object.keys(item.facts.breakdown ?? {})
    const place = lossSector || (sectors.length === 1 ? sectors[0] : '')
    const title = item.tag === 'War' && sides.length === 2
      ? sides.map(shortName).join(' vs ') + (place ? ' in ' + place : sectors.length ? ' · ' + sectors.length + ' sectors' : '')
      : item.title
    const link = storyRow(item, {title, detail: label, value,
      action: () => openAt(lossSector || plain(item.location), item.id)})
    link.title = item.title
    return link
  })
  $('lossStories').replaceChildren(...(links.length ? links : [el('p', 'lossEmpty', 'No matching battle reports yet.')]))
}

/* ---------- Galaxy map ---------- */

const VIEW = {x: -268, y: -186, w: 476, h: 320}
// Hand-placed clear of the sectors. A label hides when its faction holds nothing nearby.
const LABELS = [['boron', -240, -142], ['split', -105, -160], ['split', 14, -172], ['freesplit', 125, -142],
  ['terran', -240, -8], ['argon', -67, -22], ['antigone', -122, -7], ['teladi', 95, -48], ['paranid', 80, 52],
  ['holyorder', -10, 87], ['pioneers', -163, 107]]
const flat = (x, y, r) => [0, 1, 2, 3, 4, 5].map(k =>
  (x + r * Math.cos(k * Math.PI / 3)).toFixed(1) + ',' + (y + r * Math.sin(k * Math.PI / 3)).toFixed(1)).join(' ')
const pointed = (x, y, r) => [0, 1, 2, 3, 4, 5].map(k =>
  (x + r * Math.sin(k * Math.PI / 3)).toFixed(1) + ',' + (y + r * Math.cos(k * Math.PI / 3)).toFixed(1)).join(' ')
// Opaque blends keep gate links from showing through the sectors.
const mix = (tint, k) => '#' + [1, 3, 5].map((i, n) =>
  Math.round(parseInt(tint.slice(i, i + 2), 16) * k + [7, 11, 18][n] * (1 - k)).toString(16).padStart(2, '0')).join('')
const left = x => ((x - VIEW.x) / VIEW.w * 100).toFixed(2) + '%'
const top = y => ((y - VIEW.y) / VIEW.h * 100).toFixed(2) + '%'

let owners = {}
const ownerName = name => owners[name] ? fullName(owners[name]) : 'No owner reading yet'
function reports(name) {
  const n = galaxy.places[name] ?? 0
  return n === 0 ? 'no reports' : n === 1 ? '1 report' : n + ' reports'
}

for (const name of Object.keys(CHAPTERS)) {
  const node = button('', () => { if (overlaid() || chapterOf(state.layer) !== name) selectLayer(lastPage[name]) }, name)
  node.dataset.name = name
  $('chapters').append(node)
}
function drawTabs() {
  const chapter = chapterOf(state.layer), shown = CHAPTERS[chapter]
  for (const node of $('chapters').children) node.setAttribute('aria-pressed', node.dataset.name === chapter && !state.directory)
  $('layers').hidden = shown.length < 2 || overlaid()
  if (changed('layers', chapter)) $('layers').replaceChildren(...shown.map(layer => {
    const node = button('', () => selectLayer(layer), LAYERS[layer])
    node.dataset.layer = layer
    return node
  }))
  for (const node of $('layers').children) node.setAttribute('aria-pressed', node.dataset.layer === state.layer)
}
const plans = () => secret ? [] : (data.plans ?? []).map(p => ({...p, sector: plain(p.sector)}))
// What a layer says about one sector: a size from 0 to 1, a faction and a sentence.
function reading(name) {
  const side = galaxy.war[name]
  if (overlaid() || PAGES.includes(state.layer)) return pages?.reading(name) ?? null
  if (state.layer === 'losses' && side) {
    return {size: Math.max(1, side[state.metric]) / galaxy.peak.losses, id: side.leader,
      text: toll(side) + ' lost' + (side.credits ? ', worth ' + (side.unpriced ? 'at least ' : '') + compact(side.credits) : ', value unknown')}
  }
  if (['trade', 'empire'].includes(state.layer)) return risk?.reading(name) ?? null
  if (state.layer === 'plans') return secret ? null : invasions?.reading(name) ?? null
  return null
}
const planning = id => plans().filter(p => p.faction === id || owners[p.sector] === id)
// The bridge reports the target and phase, never a fleet's route or home port.
function planMarkers(plans) {
  const depth = new Map()
  return plans.flatMap(({faction, sector, phase}) => {
    const goal = galaxy.byName.get(sector)
    if (!goal) return []
    const [x, y, r] = goal
    const i = depth.get(sector) ?? 0
    depth.set(sector, i + 1)
    const dash = phase === 'preparing' ? '5 3' : phase === 'retreating' ? '.2 3.4' : 'none'
    const ring = r + 2.5 + 3.5 * i
    const outline = draw('polygon', {points: flat(x, y, ring), fill: 'none', stroke: color(faction),
      'stroke-width': phase === 'attacking' ? 2.4 : 1.8, 'stroke-linecap': 'round',
      'stroke-dasharray': dash, 'data-phase': phase})
    return phase === 'attacking' ? [outline, draw('polygon', {points: flat(x, y, ring - 2.1),
      fill: color(faction), 'fill-opacity': .22, stroke: '#fff', 'stroke-width': .85})] : [outline]
  })
}

function buildMap({sectors, links}) {
  const layer = () => draw('g', {})
  const overlay = {plans: layer(), names: layer(), hover: layer(), you: layer(), also: layer(), lead: layer()}
  const labels = LABELS.map(([id, x, y]) => ({id, x, y, node: draw('text', {x, y,
    fill: Object.hasOwn(blocs, id) ? color(id) : '#93a5ba'}, id === 'pioneers' ? 'Pioneers' : shortName(id))}))
  const items = sectors.map(([x, y, r, name]) => {
    const shape = draw('polygon', {points: flat(x, y, r), 'stroke-width': .8})
    const pin = draw('circle', {cx: x, cy: y, fill: '#fff'})
    const enter = () => { hover = name; drawHover() }
    const leave = () => { if (hover === name) { hover = null; drawHover() } }
    const node = button('', () => state.profile ? readSector(name) : state.directory ? visitOwner(name) : PAGES.includes(state.layer) ? pages?.filter(name)
      : state.layer === 'losses' ? filterLosses(name) : ['trade', 'empire'].includes(state.layer) ? risk?.filter(name)
      : state.layer === 'plans' ? invasions?.filter(name)
      : state.sector === name ? change({sector: ''}) : pickSector(name))
    Object.assign(node.style, {left: left(x), top: top(y), width: (r * 200 / VIEW.w).toFixed(2) + '%', height: (r * 173.2 / VIEW.h).toFixed(2) + '%'})
    node.onmouseenter = node.onfocus = enter
    node.onmouseleave = node.onblur = leave
    return {name, shape, pin, node}
  })
  const tag = el('span', 'tag'), card = el('div', 'card')
  card.hidden = true
  galaxy = {items, labels, overlay, tag, card, places: {}, war: {}, peak: {losses: 1, trade: 1}, byName: new Map(sectors.map(s => [s[3], s]))}
  $('map').replaceChildren(draw('svg', {viewBox: Object.values(VIEW).join(' '), 'aria-hidden': 'true'},
    draw('path', {d: links, stroke: '#33445a', 'stroke-width': 1.2, fill: 'none'}),
    ...items.map(i => i.shape), ...labels.map(l => l.node), ...items.map(i => i.pin),
    overlay.plans, overlay.names, overlay.hover, overlay.you, overlay.also, overlay.lead), ...items.map(i => i.node), tag, card)
  new ResizeObserver(([{contentRect}]) => {
    const next = contentRect.width ? VIEW.w / contentRect.width : unit
    if (Math.abs(next - unit) < .01) return
    unit = next
    $('map').style.setProperty('--label', labelSize().toFixed(2) + 'px')
    $('map').style.setProperty('--name', nameSize().toFixed(2) + 'px')
    changed('map', null)
    drawMap()
  }).observe($('map'))
}
// Map units per pixel. The map shrinks with its section, but its text has to stay readable.
let unit = 1
const labelSize = () => Math.min(15.5, Math.max(8.5, 12 * unit)), nameSize = () => Math.min(14, Math.max(7.5, 11.5 * unit))

// The sectors that matter most on this page: yours, then the leading reports or the largest circles.
function important(news, focus, here, marked) {
  const names = overlaid() ? [] : state.layer === 'reports' ? news.flatMap(item => sectorsOf(item).slice(0, 1))
    : state.layer === 'plans' ? marked.map(m => m.sector)
    : galaxy.items.map(i => [i.name, reading(i.name)?.size ?? 0]).filter(([, size]) => size).sort((a, b) => b[1] - a[1]).map(([name]) => name)
  return [...new Set([here, ...names])].filter(name => name !== focus && galaxy.byName.has(name)).slice(0, 7)
}
// Write each name where it covers the fewest hexagons, and leave it out where there is no room.
function drawNames(names, taken) {
  const size = nameSize(), high = size * 1.1
  const overlap = (a, b) => a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1]
  galaxy.overlay.names.replaceChildren(...names.flatMap(name => {
    const [x, y, r] = galaxy.byName.get(name), wide = name.length * size * .5 + 2
    const spots = [[x, y + r * .87 + high * .55], [x, y - r * .87 - high * .55], [x + r + wide / 2 + 1, y], [x - r - wide / 2 - 1, y]].map(([cx, cy]) => {
      const box = [cx - wide / 2, cy - high / 2, cx + wide / 2, cy + high / 2]
      const covers = [...galaxy.byName.values()].filter(([sx, sy, sr]) => overlap(box, [sx - sr * .8, sy - sr * .75, sx + sr * .8, sy + sr * .75])).length
      return {cx, cy, box, covers}
    }).filter(({box}) => box[0] > VIEW.x && box[2] < VIEW.x + VIEW.w && !taken.some(other => overlap(box, other))).sort((a, b) => a.covers - b.covers)
    if (!spots.length || spots[0].covers > 2) return []
    taken.push(spots[0].box)
    return [draw('text', {class: 'name', x: spots[0].cx, y: spots[0].cy + size * .34}, name)]
  }))
}

let keyed = false
try { keyed = localStorage.getItem('galnet.legend') === '1' } catch {}
$('showLegend').onclick = () => {
  keyed = !keyed
  try { localStorage.setItem('galnet.legend', keyed ? '1' : '0') } catch {}
  drawLegend()
}
function drawLegend() {
  $('legend').hidden = !keyed
  $('frame').classList.toggle('keyed', keyed)
  $('showLegend').setAttribute('aria-expanded', keyed)
  if (!keyed) return
  // The directory and the profiles have no circles, only colors.
  const {profile} = state, layer = overlaid() ? '' : state.layer, quiet = Object.values(owners).length < galaxy.items.length
  const circles = layer && !['reports', 'plans'].includes(layer) ? mapHint() : ''
  if (!changed('legend', [layer, profile, quiet, circles, secret])) return
  const icon = (...shapes) => draw('svg', {viewBox: '0 0 22 20', 'aria-hidden': 'true'}, ...shapes)
  const six = (attributes, r = 7) => draw('polygon', {points: flat(11, 10, r), fill: 'none', ...attributes})
  const dot = (r, attributes = {}) => draw('circle', {cx: 11, cy: 10, r, fill: '#fff', ...attributes})
  const ring = dash => six({stroke: '#f0a3dc', 'stroke-width': 1.8, 'stroke-linecap': 'round', 'stroke-dasharray': dash}, 8.5)
  const land = six({fill: '#1a2532'})
  const rows = [[icon(six({fill: mix('#3c78e6', .85)})), 'Held by the faction with this color at the top'], [icon(land.cloneNode()), 'Unclaimed'],
    ...(quiet ? [[icon(six({fill: '#070b12', stroke: '#2b3a4e'})), 'No owner reading yet']] : []),
    ...(profile ? [[icon(six({fill: color(profile)})), 'Held by ' + fullName(profile)]] : []),
    ...(layer === 'reports' ? [[icon(land.cloneNode(), dot(2.6)), 'In the news on this list'], [icon(land.cloneNode(), dot(1.8, {'fill-opacity': .6})), 'Other reports in this period']] : []),
    ...(layer === 'plans' && !secret ? [[icon(ring('none'), six({stroke: '#fff'}, 6)), 'Under attack'], [icon(ring('5 3')), 'Invasion in preparation'], [icon(ring('.2 3.4')), 'Attackers withdrawing']] : []),
    ...(circles ? [[icon(land.cloneNode(), dot(4.5, {fill: '#f6b85f'})), circles]] : []),
    ...(layer ? [[icon(six({stroke: '#fff', 'stroke-width': 1.8})), layer === 'reports' ? 'The open report, or the sector you picked' : 'The sector you picked']] : []),
    [icon(six({stroke: '#7be495', 'stroke-width': 1.8})), 'Where you are']]
  $('legend').replaceChildren(...rows.map(([mark, text]) => el('p', '', mark, el('span', '', text))))
}

const pointer = matchMedia('(hover:hover)')
const INTENT = {attacking: ' is attacking', preparing: ' prepares to attack', retreating: ' is withdrawing'}
// What is known about a sector, beside the pointer. Touch screens show the short line below the map instead.
function drawCard(spot) {
  const {card} = galaxy
  card.hidden = !spot || !pointer.matches
  if (card.hidden) return
  const [x, y, r, name] = spot, id = owners[name], text = reading(name)?.text
  const threats = secret || state.layer === 'plans' ? [] : plans().filter(p => p.sector === name).slice(0, 3)
  const story = state.layer === 'reports' && !overlaid() && data.news.find(item => sectorsOf(item).includes(name))
  card.replaceChildren(el('b', '', name), el('span', 'owner', id && id !== 'ownerless' ? hex(color(id)) : null, ownerName(name)),
    ...(text ? [el('span', '', text[0].toUpperCase() + text.slice(1))] : []),
    ...threats.map(p => el('span', '', fullName(p.faction) + INTENT[p.phase])),
    ...(galaxy.places[name] ? [el('span', '', reports(name) + ' in ' + span(state.hours))] : []),
    ...(story ? [el('span', 'story', clock(story.time) + ' · ' + story.title)] : []),
    ...(plain(data.sector) === name ? [el('span', 'you', 'You are here')] : []))
  // Stay inside the section, on the side with more room.
  const map = $('map').getBoundingClientRect(), frame = $('frame').getBoundingClientRect()
  const px = (x - VIEW.x) / unit, py = (y - VIEW.y) / unit, gap = r / unit + 8
  const [lowX, highX] = [frame.left - map.left + 4, frame.right - map.left - card.offsetWidth - 4]
  const [lowY, highY] = [frame.top - map.top + 4, frame.bottom - map.top - card.offsetHeight - 4]
  const beside = px + gap <= highX ? px + gap : px - gap - card.offsetWidth
  card.style.left = Math.max(lowX, Math.min(highX, beside)) + 'px'
  card.style.top = Math.max(lowY, Math.min(highY, py - card.offsetHeight / 2)) + 'px'
}

function drawHover() {
  const spot = hover && galaxy.byName.get(hover)
  galaxy.overlay.hover.replaceChildren(...(spot ? [draw('polygon', {points: flat(...spot), fill: '#fff', 'fill-opacity': .18, stroke: '#fff'})] : []))
  drawCard(spot)
  if (spot && !pointer.matches) {
    changed('readout', null)
    $('readout').replaceChildren(el('b', '', hover), ' ' + ownerName(hover) + ', ' + (reading(hover)?.text ?? reports(hover)))
    return
  }
  const text = mapHint()
  if (changed('readout', text)) {
    $('readout').title = text
    $('readout').replaceChildren(text)
  }
}
function mapHint() {
  if (state.directory && !state.profile) return 'Select a sector to open the profile of its owner.'
  const paged = PAGES.includes(state.layer), quiet = state.layer !== 'reports' && !galaxy.items.some(i => reading(i.name))
  if (state.profile) return 'Bright sectors belong to ' + fullName(state.profile) + '. Select a sector to read its reports.'
  const period = span(state.hours)
  const hint = {
    reports: 'Select a sector to read its reports. Dark sectors are unclaimed.',
    losses: quiet ? 'No mapped losses in ' + period + '.' : 'Circle size shows ' +
      (state.metric === 'count' ? 'assets lost' : 'value lost') + '. Color shows who lost most. Select a sector to filter.',
    trade: ['trade', 'empire'].includes(state.layer) ? risk?.hint() ?? 'Restart the GalNet News server to load trade risk.' : '',
    plans: secret ? 'Intelligence reports are hidden.' : !Object.keys(data.scores ?? {}).length && !data.stale ? 'No reading yet. Invasion plans need GalNet News 1.09.'
      : invasions?.hint() ?? 'Restart the GalNet News server to load invasions.'
  }[state.layer === 'empire' ? 'trade' : state.layer]
  return paged ? data === demo ? 'This page needs a live game.' : pages?.hint() ?? '' : hint
}
// Pages that show more than a player could learn by flying around.
const sensitive = () => overlaid() || ['plans', 'strength', 'wars', 'economies'].includes(state.layer)
$('intel').onclick = () => {
  secret = !secret
  try { localStorage.setItem('galnet.hideIntel', secret ? '1' : '0') } catch {}
  if (secret && data !== demo) for (const list of ['news', 'wire']) data[list] = withoutIntel(data[list])
  render()
  if (data !== demo) refresh()
}

function drawMap() {
  if (!galaxy) return
  owners = Object.fromEntries(Object.entries(data.owners ?? {}).map(([name, id]) => [plain(name), id]))
  const {news, lead, nearby} = current()
  const listed = new Set(nearby ? [] : news.flatMap(sectorsOf))
  // Older servers do not count every report, so fall back to the ones on screen.
  galaxy.places = {}
  const places = secret ? data.publicPlaces : data.places
  for (const [name, n] of Object.entries(places ?? {})) galaxy.places[plain(name)] = n
  if (!places) for (const name of data.news.flatMap(sectorsOf)) galaxy.places[name] = (galaxy.places[name] ?? 0) + 1

  const losses = state.layer === 'losses', panel = PANELS[state.layer], subject = state.profile || state.channel
  const paged = overlaid() || PAGES.includes(state.layer)
  galaxy.war = losses ? ledger.map : Object.fromEntries(Object.entries(data.war?.sectors ?? {}).map(([name, side]) => [plain(name), side]))
  const sides = Object.values(galaxy.war)
  galaxy.peak = {losses: ledger && losses ? Math.max(1, ...sides.map(s => s[state.metric])) : 1}

  const spots = panel || overlaid() || state.mission ? [] : nearby ? [state.sector] : sectorsOf(lead).filter(name => galaxy.byName.has(name))
  const focus = overlaid() ? '' : panel ? state[panel] : state.sector || spots[0]
  const here = plain(data.sector)
  $('openMap').href = lastMapPath && lastContext === newsContext() ? lastMapPath
    : '/map' + (focus && galaxy.byName.has(focus) ? '#sector=' + encodeURIComponent(focus) : '')
  const phase = {prepare_for_invasion: 'preparing', beachhead: 'attacking', retreat: 'retreating'}[lead.facts?.phase]
  const marked = overlaid() ? [] : state.layer === 'plans' ? secret ? [] : (invasions?.markers() ?? []).map(({faction, sector, phase}) => ({faction, sector, phase}))
    .sort((a, b) => Number(b.phase === 'attacking') - Number(a.phase === 'attacking')) : panel ? []
    : !secret && lead.tag === 'Intel' && phase ? [{faction: lead.facts.attacker, sector: plain(lead.location), phase}] : []
  if (!changed('map', [state.layer, state.hours, state.metric, marked, paged ? pages?.key() : state.layer === 'reports' ? 0 : ['trade', 'empire'].includes(state.layer) ? risk?.key() : galaxy.war, secret, owners, galaxy.places, [...listed], spots, focus, here, subject, state.sector, overlaid()])) return
  const plainMap = ['reports', 'territory'].includes(state.layer)
  for (const {name, shape, pin, node} of galaxy.items) {
    const id = owners[name]
    const free = id === 'ownerless'
    const read = reading(name)
    const strength = free ? 1 : !plainMap && !subject ? .3 : !subject ? (Object.hasOwn(blocs, id ?? '') ? .5 : .4) : id === subject ? .9 : .15
    shape.setAttribute('fill', id ? mix(free ? '#1a2532' : color(id), strength) : '#070b12')
    shape.setAttribute('stroke', id ? 'none' : '#2b3a4e')
    const known = !!galaxy.places[name]
    // Compare circles by area, and keep the smallest visible.
    pin.setAttribute('r', state.layer !== 'reports' || overlaid() ? read?.size ? (1.8 + 9 * Math.sqrt(read.size)).toFixed(1) : 0
      : !known ? 0 : listed.has(name) ? 2.4 : 1.6)
    pin.setAttribute('fill', read ? read.tint ?? color(read.id) : '#fff')
    pin.setAttribute('stroke', read ? '#070b12' : 'none')
    pin.setAttribute('fill-opacity', read || listed.has(name) ? 1 : .6)
    node.className = known ? 'news-here' : ''
    node.tabIndex = (panel ? !!read : known) ? 0 : -1
    node.setAttribute('aria-label', name + ', ' + (read?.text ? read.text + ', ' : '') + reports(name))
    node.setAttribute('aria-pressed', (panel ? state[panel] : state.sector) === name)
  }
  galaxy.overlay.plans.replaceChildren(...planMarkers(marked))
  const you = galaxy.byName.get(here)
  galaxy.overlay.you.replaceChildren(...(you ? [draw('polygon', {points: flat(you[0], you[1], you[2] + .4), fill: 'none', stroke: '#7be495', 'stroke-width': 1.8})] : []))
  galaxy.overlay.also.replaceChildren(...spots.filter(name => name !== focus).map(name => {
    const [x, y, r] = galaxy.byName.get(name)
    return draw('polygon', {points: flat(x, y, r + .4), fill: 'none', stroke: '#fff'})
  }))
  const spot = focus && galaxy.byName.get(focus)
  galaxy.tag.hidden = !spot
  let covered = () => false
  const taken = [], names = important(news, focus, here, marked)
  // No name may cover a hexagon that matters itself.
  for (const [x, y, r] of [...names, focus].map(name => galaxy.byName.get(name)).filter(Boolean)) taken.push([x - r * .8, y - r * .8, x + r * .8, y + r * .8])
  if (spot) {
    const [x, y, r] = spot
    const below = y < -140
    const side = below ? 1 : -1
    galaxy.overlay.lead.replaceChildren(draw('path', {d: 'M-900 ' + y + 'H' + (x - r), stroke: '#fff', 'stroke-width': .7, fill: 'none'}),
      draw('polygon', {points: flat(x, y, r + 1), fill: 'none', stroke: '#fff', 'stroke-width': 1.8}))
    galaxy.tag.textContent = focus
    const half = Math.ceil(galaxy.tag.offsetWidth / 2)
    Object.assign(galaxy.tag.style, {left: `clamp(${half}px, ${left(x)}, 100% - ${half}px)`, top: top(y + side * (r + 4)),
      translate: '-50% ' + (below ? '0' : '-100%')})
    covered = l => Math.abs(l.x - x) < 62 && Math.abs(l.y - 3 - (y + side * (r + 11))) < 13
    const wide = galaxy.tag.offsetWidth * unit / 2 + 2, high = galaxy.tag.offsetHeight * unit, edge = y + side * (r + 4)
    taken.push([x - wide, Math.min(edge, edge + side * high) - 2, x + wide, Math.max(edge, edge + side * high) + 2])
  } else galaxy.overlay.lead.replaceChildren()
  for (const label of galaxy.labels) {
    const home = galaxy.items.some(({name}) => owners[name] === label.id &&
      Math.hypot(galaxy.byName.get(name)[0] - label.x, galaxy.byName.get(name)[1] - label.y) < 60)
    const shown = home && !covered(label)
    label.node.setAttribute('opacity', !shown ? 0 : subject && subject !== label.id ? .35 : 1)
    const wide = label.node.textContent.length * labelSize() * .26
    if (shown) taken.push([label.x - wide, label.y - labelSize() * .8, label.x + wide, label.y + labelSize() * .2])
  }
  drawNames(names, taken)
  drawHover()
  drawLegend()
}

/* ---------- Relations ---------- */

const ORDER = ['argon', 'antigone', 'boron', 'teladi', 'paranid', 'split', 'holyorder', 'terran', 'xenon']
const STANCE = {
  W: {fill: '#b63542', stroke: '#df535c', ink: '#fff', mark: 'm-4 -4 8 8m0 -8 -8 8'},
  E: {fill: '#49232e', stroke: '#843740', ink: '#ffadb1', mark: 'm-4 0h8'},
  A: {fill: '#90e3b6', stroke: '#acecc5', ink: '#0b2e21', mark: 'm-4.5 0h9m-4.5 -4.5v9'},
  N: {fill: '#101a27', stroke: '#2b3c50', ink: '#b6c7d8', mark: ''}
}
function cell(x, y, r, kind) {
  const s = STANCE[kind]
  return draw('g', {}, draw('polygon', {points: pointed(x, y, r), fill: s.fill, stroke: s.stroke}),
    draw('path', {d: 'M' + x + ' ' + y + s.mark, stroke: s.ink, 'stroke-width': 1.9, 'stroke-linecap': 'round', fill: 'none'}))
}
let folded = false
try { folded = localStorage.getItem('galnet.folded') === '1' } catch {}
function drawFold() {
  $('band').hidden = folded
  $('fold').textContent = folded ? 'Show relations' : 'Hide relations'
  $('fold').title = 'Relations, war footing and your situation'
  $('fold').setAttribute('aria-expanded', !folded)
}
$('fold').onclick = () => {
  folded = !folded
  try { localStorage.setItem('galnet.folded', folded ? '1' : '0') } catch {}
  drawFold()
}
drawFold()
let roof = null, hoveredPair = null, pinnedPair = null
const chosen = () => state.tab === 'war' ? state.faction ?? (state.channel || null) : state.channel || null
// In Relations, null follows the news channel and an empty selection shows the whole triangle.
const relationFocus = () => state.tab === 'war' ? chosen() : (state.faction ?? state.channel) || null
for (const [tab, label] of [['relations', 'Relations'], ['war', 'War footing']]) {
  const node = button('', () => {
    if (tab !== state.tab && !ORDER.includes(state.faction)) state.faction = null
    state.tab = tab
    render()
  }, label)
  node.dataset.tab = tab
  $('tabs').append(node)
}
function showFooting(id) {
  const same = state.tab === 'war' && chosen() === id
  Object.assign(state, same ? {tab: 'relations', faction: null} : {tab: 'war', faction: id})
  if (!state.sides.includes(id)) state.sides = []
  render()
}

// Losses run outward from the center: the faction's own to the left, its enemy's to the right.
function drawFront({us, them, lost, won, sectors}, peak, named) {
  const detail = side => toll(side) + (side.credits ? ', worth ' + (side.unpriced ? 'at least ' : '') +
    side.credits.toLocaleString('en-US') + ' Cr' : side.unpriced ? ', value unknown' : '')
  const bar = (id, side, cls) => {
    const node = el('i', cls)
    node.style.width = side.credits ? 'max(3px, ' + (100 * side.credits / peak).toFixed(1) + '%)' : '0'
    node.style.background = color(id)
    return el('span', 'half ' + cls, node)
  }
  const heading = [...(named ? [] : [hex(color(us)), el('b', '', shortName(us))]), hex(color(them)), el('b', '', shortName(them))]
  const node = button(named ? 'front' : 'front both', () => showFooting(named ? them : us), el('span', 'names', ...heading),
    el('span', 'bars', el('span', 'sum', amount(lost)), bar(us, lost, 'left'), bar(them, won, 'right'), el('span', 'sum', amount(won))))
  node.title = [shortName(us) + ' lost ' + detail(lost),
    shortName(them) + ' lost ' + detail(won),
    sectors.length ? 'Heaviest losses: ' + sectors.join(', ') : '', 'Select to see the war footing of ' + fullName(named ? them : us)].filter(Boolean).join('\n')
  return node
}
function intentions(id) {
  if (!id) return []
  const all = planning(id), few = list => list.slice(0, 2).join(', ') + (list.length > 2 ? ' and ' + (list.length - 2) + ' more' : '')
  const own = phase => all.filter(p => p.faction === id && p.phase === phase).map(p => p.sector)
  const against = phase => all.filter(p => p.faction !== id && p.phase === phase)
  return [...against('attacking').map(p => [p.faction, fullName(p.faction) + ' is invading ' + p.sector]),
    ...[['attacking', 'Invading '], ['retreating', 'Retreating from '], ['preparing', 'Preparing to invade ']]
      .filter(([phase]) => own(phase).length).map(([phase, text]) => [id, text + few(own(phase))]),
    ...(against('preparing').length ? [[against('preparing')[0].faction, 'Under threat: ' + few([...new Set(against('preparing').map(p => p.sector))])]] : [])].slice(0, 2)
}
function drawFooting() {
  const id = chosen(), view = footing(data.war, id)
  const goals = intentions(id)
  if (!changed('footing', [id, view, goals, state.hours, view.since > data.time - state.hours * 3600, data.war === undefined])) return
  const note = data.war === undefined ? 'Restart the GalNet News server to load the war record.'
    : id ? footingSummary(view, state.hours, data.time)
    : view.rows.length ? 'Select a faction to see every front it is fighting on.' : 'No confirmed losses between factions in ' + span(state.hours) + '.'
  const rows = view.rows.slice(0, goals.length ? 3 : 4), more = view.rows.length - rows.length
  const key = rows.length ? [el('p', id ? 'key' : 'key both', el('span', '', id ? shortName(id) + ' losses' : 'Lost'), el('span', '', id ? 'Enemy losses' : 'Lost'))] : []
  const intent = goals.map(([faction, text]) => el('p', 'goal', hex(color(faction)), text))
  $('footing').replaceChildren(el('p', 'copy', note), ...key, ...rows.map(row => drawFront(row, view.peak, !!id)),
    ...(more > 0 ? [el('p', 'copy', more + (more === 1 ? ' smaller front' : ' smaller fronts'))] : []), ...intent,
    ...(rows.length ? [button('link', () => { state.openWar = ''; selectLayer('wars') }, 'Compare both sides on the Wars page')] : []))
}

function selectRelation(id) {
  hoveredPair = pinnedPair = null
  if (state.tab === 'war') return showFooting(id)
  state.faction = relationFocus() === id ? '' : id
  drawRelations()
}

function pairCell(a, b, i, j, kind) {
  const x = 14 + (i + j) * 14, y = roof.height - 12 - (j - i - 1) * 24.25
  const node = cell(x, y, 14.85, kind), key = a + '-' + b
  const [face, mark] = node.children
  const label = draw('text', {x, y: y + 3.55, 'text-anchor': 'middle', fill: STANCE[kind].ink})
  node.append(label)
  node.setAttribute('role', 'button')
  node.setAttribute('tabindex', roof.cells.length ? -1 : 0)
  node.setAttribute('aria-label', [shortName(a), shortName(b), relations[kind]].join(', '))
  node.onpointerenter = event => {
    if (event.pointerType !== 'touch') { hoveredPair = key; lightRelations() }
  }
  node.onpointerleave = node.onblur = () => {
    if (hoveredPair === key) { hoveredPair = null; lightRelations() }
  }
  node.onfocus = () => {
    if (node.matches(':focus-visible')) { hoveredPair = key; lightRelations() }
  }
  node.onclick = () => {
    pinnedPair = pinnedPair === key ? null : key
    hoveredPair = null
    lightRelations()
  }
  node.onkeydown = event => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault()
      node.onclick()
      return
    }
    const step = {ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1}[event.key]
    if (!step) return
    event.preventDefault()
    pinnedPair = null
    const cells = roof.cells
    const next = cells[(cells.findIndex(c => c.key === key) + step + cells.length) % cells.length].node
    node.setAttribute('tabindex', -1)
    next.setAttribute('tabindex', 0)
    next.focus()
  }
  return {a, b, i, j, x, y, kind, key, node, face, mark, label}
}

$('roof').onkeydown = event => {
  if (event.key === 'Escape') {
    hoveredPair = pinnedPair = null
    lightRelations()
  }
}

function drawRelations() {
  if (changed('relationContext', [data.run, state.tab, state.channel, relationFocus()])) hoveredPair = pinnedPair = null
  for (const node of $('tabs').children) node.setAttribute('aria-pressed', node.dataset.tab === state.tab)
  const sides = state.tab === 'war' && state.sides.length > 1 ? state.sides : []
  if (changed('sides', [sides, chosen()])) {
    $('sides').replaceChildren(...sides.map(side => {
      const node = button('', () => { state.faction = side; render() }, hex(color(side)), shortName(side))
      node.setAttribute('aria-pressed', side === chosen())
      return node
    }))
  }
  $('stances').hidden = state.tab === 'war'
  $('footing').hidden = state.tab !== 'war'
  const rows = data.factions
  if (changed('roof', rows.map(r => [r.id, r.relations]))) {
    changed('relationHighlight', null)
    const ids = ORDER.filter(id => rows.some(r => r.id === id))
    const height = (ids.length - 1) * 24.25 + 8
    roof = {cells: [], names: [], height, guides: draw('g', {'pointer-events': 'none', 'aria-hidden': 'true'})}
    ids.forEach((a, i) => ids.slice(i + 1).forEach((b, k) => {
      roof.cells.push(pairCell(a, b, i, i + k + 1, stance(rows, a, b)))
    }))
    for (const id of ids) {
      const node = button('', () => selectRelation(id), blocs[id][0])
      node.style.setProperty('--faction', color(id))
      roof.names.push({id, node})
    }
    $('roof').replaceChildren(draw('svg', {viewBox: '0 0 ' + ids.length * 28 + ' ' + height, role: 'group',
      'aria-label': 'Faction relationships. Use arrow keys to explore, Enter to pin and Escape to clear.'},
      ...roof.cells.map(c => c.node), roof.guides), el('div', 'names', ...roof.names.map(n => n.node)))
  }
  const summary = relationSummary(rows, state.tab === 'relations' ? relationFocus() : state.channel)
  if (changed('stances', summary)) {
    $('stances').replaceChildren(...summary.flatMap(({state: kind, text}) => [
      draw('svg', {viewBox: '-10 -11 20 22', 'aria-hidden': 'true'}, cell(0, 0, 10, kind)),
      el('dt', '', relations[kind]), el('dd', '', text)]))
  }
  if (state.tab === 'war') drawFooting()
  lightRelations()
}
function lightRelations() {
  const picked = relationFocus()
  const active = roof.cells.find(c => c.key === (pinnedPair ?? hoveredPair))
  const score = active && data.scores?.[active.a]?.[active.b]
  if (!changed('relationHighlight', [state.tab, picked, active?.key, pinnedPair, score])) return
  const pair = active && [active.a, active.b]
  const focused = !pair && roof.names.some(n => n.id === picked)
  for (const c of roof.cells) {
    const other = c.a === picked ? c.b : c.b === picked ? c.a : null
    const code = focused && other ? blocs[other][0] : ''
    c.node.setAttribute('opacity', pair ? c === active ? 1 : .27 : focused && !other ? .19 : 1)
    c.node.setAttribute('aria-pressed', c.key === pinnedPair)
    c.face.setAttribute('stroke', c === active ? '#f1f6ff' : STANCE[c.kind].stroke)
    c.face.setAttribute('stroke-width', c === active ? 1.6 : 1)
    c.mark.setAttribute('display', code ? 'none' : 'inline')
    if (c.label.textContent !== code) c.label.textContent = code
  }
  roof.guides.replaceChildren()
  if (active) {
    const {x, y, i, j} = active
    for (const index of [i, j]) {
      // Start just outside the selected hexagon and finish at the label's color bar.
      const line = {x1: x, y1: y, x2: 14 + index * 28, y2: roof.height + 8, 'stroke-dasharray': '0 15 500'}
      roof.guides.append(draw('line', {...line, stroke: '#070b12', 'stroke-width': 4}),
        draw('line', {...line, stroke: color(roof.names[index].id), 'stroke-width': 1.7}))
    }
  }
  for (const {id, node} of roof.names) {
    node.title = (state.tab === 'war' ? 'War footing of ' : 'Relations of ') + fullName(id)
    node.setAttribute('aria-label', node.title)
    node.setAttribute('aria-pressed', picked === id)
    node.className = pair ? pair.includes(id) ? 'lit' : 'dim' : focused ? picked === id ? 'lit' : 'quiet' : ''
  }
  let title = picked ? fullName(picked) : state.tab === 'war' ? 'The biggest wars' : 'Who stands with whom'
  if (pair) {
    const view = (a, b) => relations[data.factions.find(r => r.id === a).relations[b]].toLowerCase()
    const [a, b] = pair
    title = view(a, b) === view(b, a) ? shortName(a) + ' and ' + shortName(b) + ': ' + view(a, b)
      : shortName(a) + ' to ' + shortName(b) + ': ' + view(a, b) + '. In return: ' + view(b, a) + '.'
  }
  if (Number.isInteger(score)) title += ' (' + score + ')'
  $('relationProfile').hidden = !picked || !!pair
  if ($('relation').textContent !== title) $('relation').textContent = title
}

/* ---------- Your situation and the wire ---------- */

function drawYou() {
  const mission = data.missions.find(m => m.tag.startsWith('Active'))
  if (!changed('you', [mission, data.sector, data.ship, data.offers, data.watching, data.missedIncidents, data.lan, data === demo])) return
  const parts = mission ? [el('p', 'label', mission.tag), el('h2', '', mission.title), el('p', 'copy', mission.body),
    ...(mission.reward ? [el('p', 'muted', 'Reward: ' + mission.reward)] : []),
    button('link', () => { selectLayer('reports'); state.mission = true; render() }, 'Read the briefing')]
    : [el('h2', '', 'No active mission')]
  parts.push(el('p', 'here', 'You are in ' + data.sector + ' aboard ' + data.ship),
    el('p', '', data.offers + (data.offers === 1 ? ' offer' : ' offers') + ' on the mission board'))
  if (data !== demo && !data.watching) parts.push(el('p', 'muted', 'Waiting for combat and economy reports'))
  if (data.missedIncidents) parts.push(el('p', 'muted', data.missedIncidents + ' observations missed'))
  // Phones already have the address.
  if (data.lan && ['localhost', '127.0.0.1'].includes(location.hostname)) parts.push(el('p', 'muted', 'On your phone: ' + data.lan))
  $('you').replaceChildren(...parts)
}

const wire = () => data.wire?.length ? data.wire : data.news
function drawWire() {
  const items = wire()
  const item = items[wireIndex % items.length]
  $('next').disabled = items.length < 2
  $('wire').disabled = !item
  if (!changed('wire', [item?.id, item?.title])) return
  $('wire').replaceChildren(...(item ? [el('time', '', clock(item.time)), item.title] : ['No other reports']))
  $('wire').onclick = () => {
    openAt(sectorsOf(item).find(name => galaxy?.byName.has(name)), item.id)
  }
}
$('next').onclick = () => { wireIndex++; drawWire() }
const calm = matchMedia('(prefers-reduced-motion: reduce)')
setInterval(() => {
  if (!newsView.hidden && !calm.matches && !document.querySelector('footer:hover,footer:focus-within')) { wireIndex++; drawWire() }
}, 8000)

/* ---------- Live data ---------- */

function status(text) {
  $('source').textContent = text
  $('source').className = text.toLowerCase()
  $('source').title = text === 'Live' ? performanceNote(data.performance, data.collection) : ''
}
let pollTimer, request = 0
function refresh() {
  clearTimeout(pollTimer)
  poll()
}
async function poll() {
  if (newsView.hidden) return
  const mine = ++request
  try {
    // A sector page needs every report, not only the front page.
    const query = state.sector ? '&view=all&channel=' : '&view=' + state.view + '&channel=' + state.channel
    const panel = state.profile ? '&page=profile&faction=' + encodeURIComponent(state.profile) : state.directory ? '&page=factions' : PAGES.includes(state.layer) ? '&page=' + state.layer
      : {losses: '&losses=1', trade: '&risk=1', empire: '&risk=1', plans: '&invasions=1'}[state.layer] ?? ''
    const response = await fetch('/snapshot?hours=' + state.hours + query + panel, {signal: AbortSignal.timeout(5000)})
    const frame = await response.json()
    if (request !== mine) return
    if (!validFrame(frame)) throw Error('No fresh snapshot')
    if (data !== demo && data.run !== frame.run) {
      lastMapPath = null
      lossReturn = lossScroll = null
      Object.assign(state, {sector: '', lossSector: '', riskSector: '', planSector: '', pageSector: '', expanded: null, id: null, mission: false})
    }
    data = edition(frame)
    if (secret) for (const list of ['news', 'wire']) data[list] = withoutIntel(data[list])
    // Follow the selected dispatch into its parent report when coverage expands.
    if (state.id != null) {
      const parent = data.news.find(n => n.dispatches?.some(d => d.id === state.id))
      if (parent) {
        opening = state.id
        state.id = parent.id
        if (state.sector && !sectorsOf(parent).includes(state.sector)) state.sector = ''
      }
    }
    if (state.channel && !data.factions.some(f => f.id === state.channel)) state.channel = ''
    render()
    status(frame.stale ? 'Stale' : 'Live')
  } catch (error) {
    if (request !== mine) return
    if (error instanceof TypeError && error.stack?.includes('render')) console.error(error)
    if (data !== demo) data = {...data, stale: true}
    status(data === demo ? 'Demo' : 'Stale')
    render()
  } finally { if (request === mine) pollTimer = setTimeout(poll, document.hidden ? 30000 : 2000) }
}
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) refresh()
})

try {
  const {riskPanel} = await import('./risk.mjs')
  risk = riskPanel({$, el, button, hex, changed, state, render, storyRow, about})
} catch (error) { console.error(error) }
try {
  const {invasionPanel} = await import('./invasions.mjs')
  invasions = invasionPanel({$, el, button, hex, changed, state, render, storyRow, openAt, faction: chosen, hidden: () => secret, about})
} catch (error) { console.error(error) }
// Every way out of a profile leaves a way back to it.
const readSector = name => visit({layer: 'reports', sector: name, channel: '', id: null})
function visitOwner(name) {
  if (owners[name] && owners[name] !== 'ownerless') openProfile(owners[name])
  else readSector(name)
}
try {
  const {pagesPanel} = await import('./pages.mjs')
  pages = pagesPanel({$, el, draw, button, hex, mix, changed, state, render, storyRow, about, openAt, openProfile, intentions, hidden: () => secret,
    holder: name => owners[name], pickSector: readSector, pickOperator, operator,
    openWar: key => visit({layer: 'wars', openWar: key, pageSector: '',
      // An explicit profile link takes priority over an unrelated channel inherited from another page.
      channel: key.split('+').includes(state.channel) ? state.channel : ''}),
    // Opens a page for one faction. Smaller ones have no channel, so only some pages can show them alone.
    openPage: (layer, id) => visit({layer, faction: null, sides: [], expanded: layer === 'losses' ? id : null, id: null,
      channel: data.factions.some(f => f.id === id) ? id : '', ...(PANELS[layer] ? {[PANELS[layer]]: ''} : {sector: '', view: 'all'}),
      ...(layer === 'supply' ? {trade: {...NO_TRADE, owner: data.factions.some(f => f.id === id) ? '' : id}} : {})})})
} catch (error) { console.error(error) }
try {
  buildMap(await import('./galaxy.mjs'))
} catch {
  $('map').append(el('p', 'notice', 'Restart the GalNet News server to load the galaxy map.'))
}
// Keep real links for bookmarks and modified clicks. Ordinary clicks switch
// views without leaving this document, including when it started at /map.
let navigation = 0
async function route(initial = false) {
  const turn = ++navigation
  const target = new URLSearchParams(location.hash.slice(1))
  const sector = plain(target.get('sector')), faction = target.get('faction'), story = Number(target.get('story'))
  if (location.pathname === '/map') {
    const resume = lastMapPath === location.pathname + location.hash
    try {
      const map = await loadMap()
      if (turn !== navigation) return
      if (!newsView.hidden) newsScroll = window.scrollY
      clearTimeout(pollTimer)
      request++
      newsView.hidden = true
      mapView.hidden = false
      $('openMap').removeAttribute('title')
      document.title = 'GalNet News · Galaxy map'
      map.showMap(resume ? null : sector, state.hours)
      if (!initial) mapRoot.getElementById('backNews').focus({preventScroll: true})
      return
    } catch (error) {
      if (turn !== navigation) return
      console.error(error)
      history.replaceState(null, '', '/')
      $('openMap').title = 'Map unavailable. Click to retry.'
    }
  }
  const returning = !mapView.hidden
  if (returning) lastMapPath = fullMap.hideMap()
  mapView.hidden = true
  newsView.hidden = false
  document.title = 'GalNet News · X4: Foundations'
  if (/^[a-z_]{1,40}$/.test(faction ?? '')) {
    history.replaceState(null, '', '/')
    Object.assign(state, {profile: null, directory: false, trail: []})
    openProfile(faction)
    if (data === demo) refresh()
    window.scrollTo(0, 0)
  } else if (galaxy?.byName.has(sector)) {
    history.replaceState(null, '', '/')
    Object.assign(state, {profile: null, directory: false, trail: []})
    if (story) openStory(story, {sector, channel: ''})
    else {
      state.layer = 'reports'
      pickSector(sector)
    }
    if (data === demo) refresh()
    window.scrollTo(0, 0)
  } else {
    if (returning) window.scrollTo(0, newsScroll)
    refresh()
  }
  if (returning) {
    lastContext = newsContext()
    if (lastMapPath) $('openMap').href = lastMapPath
    $('openMap').focus({preventScroll: true})
  }
}
function switchView(event) {
  if (event.defaultPrevented || event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return
  const link = event.target.closest('a[href]')
  if (!link || link.origin !== location.origin) return
  event.preventDefault()
  history.pushState(null, '', link.href)
  route()
}
$('openMap').addEventListener('click', switchView)
mapRoot.addEventListener('click', switchView)
addEventListener('popstate', () => route())
status('Demo')
render()
route(true)
