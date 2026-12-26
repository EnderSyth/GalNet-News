// Two independent readings. The factory survey includes all production lines.
// The three resource columns cover seven common inputs. Scrap Metal is separate.
import {clock, compact, fullName, span} from './feed.mjs'

const names = ['Energy Cells','Ore','Silicon','Ice','Hydrogen','Helium','Methane',
  'Advanced Composites','Advanced Electronics','Antimatter Cells','Antimatter Converters','BoFu','BoGas',
  'Chelt Meat','Claytronics','Computronic Substrate','Drone Components','Engine Parts','Field Coils',
  'Food Rations','Graphene','Hull Parts','Khaak Alloy','Maja Dust','Maja Snails','Meat','Medical Supplies',
  'Metallic Microlattice','Microchips','Missile Components','Nostrop Oil','Plankton','Plasma Conductors',
  'Protein Paste','Quantum Tubes','Refined Metals','Scanning Arrays','Scruffin Fruits','Shield Components',
  'Silicon Carbide','Silicon Wafers','Smart Chips','Soja Beans','Soja Husk','Space Fuel','Spaceweed',
  'Spices','Stimulants','Sunrise Flowers','Superfluid Coolant','Swamp Plant','Teladianium','Terran MRE',
  'Turret Components','Water','Weapon Components','Wheat','Nividium','Scrap Metal','Raw Scrap']
const labels = new Map(names.map(name => [name.replaceAll(' ', '').toLowerCase(), name]))
labels.set('multi', 'Multiple products')
const recyclers = new Map([
  ['scraprecycler', 'Scrap recycling · Hull Parts and Claytronics'],
  ['terranscraprecycler', 'Scrap recycling · Computronic Substrate and Silicon Carbide']
])
labels.set('research_module_dock', 'Dock research')
labels.set('khaakalloy', 'Allographyne')
labels.set('khaakscrapmetal', 'Allographyne Fragments')
labels.set('rawkhaakscrap', 'Allographyne Scrap')
labels.set('scruffinfruits', 'Scruffin Fruit')
labels.set('spacefuel', 'Spacefuel')
export const wareLabel = (key, names) => recyclers.get(key) || names?.[key] || labels.get(key) || fullName(key)
const format = n => Math.round(n).toLocaleString('en-US')
const sum = list => list.reduce((a,b) => a+b, 0)
// Match collection.STATES. Only factions are ranked by the selected count.
const statuses = {run:'Running', wait:'Needs inputs', full:'Storage full', paused:'Paused', other:'Other'}
export const factoryRanks = {total:'Total lines', ...statuses}
const phaseKeys = Object.keys(statuses)
export const phases = Object.values(statuses)
const shortLabels = ['running', 'waiting', 'full', 'paused', 'other']
export const tints = ['#76debb', '#ffca65', '#b79bec', '#e58d87', '#657689']
const groups = [['Energy', [0], '#ffca65'], ['Minerals & ice', [1,2,3], '#91c9ff'], ['Gases', [4,5,6], '#70dbc5']]
const worstFirst = (a,b) => b.counts[1]-a.counts[1] || sum(b.counts)-sum(a.counts) || a.title.localeCompare(b.title)

export function factories(reading, channel, names, rank = 'total') {
  const phase = phaseKeys.indexOf(rank)
  return Object.entries(reading?.owners ?? {}).filter(([id]) => !channel || channel===id).map(([id, row]) => {
    const products = Object.entries(row.products).map(([ware, p]) => {
      const inputs = Object.entries(p.missing).sort(([a,n],[b,m]) => m-n || a.localeCompare(b))
      return {ware, title: wareLabel(ware,names), counts: p.counts, inputs}
    }).sort(worstFirst)
    const counts = phases.map((_,i) => sum(products.map(p => p.counts[i])))
    return {id, title: fullName(id), sites: row.sites, counts, total:sum(counts), products}
  }).sort((a,b) => (phase < 0 ? 0 : b.counts[phase] - a.counts[phase]) ||
    b.total - a.total || a.title.localeCompare(b.title))
}

// A live survey matches a station shortage to the ingredients of its waiting
// lines. A line can appear under several inputs, so never sum across inputs.
export function inputShortages(products) {
  const inputs = new Map()
  for (const product of products) {
    for (const [ware, count] of product.inputs) {
      if (!inputs.has(ware)) inputs.set(ware, {ware, total:0, uses:[]})
      const input = inputs.get(ware)
      input.total += count
      input.uses.push({title:product.title, count})
    }
  }
  return [...inputs.values()].sort((a,b) => b.total-a.total || a.ware.localeCompare(b.ware))
}

export function totals(values, volumes) {
  return values && groups.map(([,indices], g) => sum(indices.map(i => values[i] * (g ? volumes[i] : 1))))
}

export function difference(n, prior) {
  if (prior == null) return ''
  if (!prior) return n ? 'Started' : ''
  const change = Math.round(100*(n/prior-1))
  return (change > 0 ? '+' : '') + change + '%'
}

// A pair records one direction only. In partner view both columns are still
// from the selected faction's perspective.
export function balances(pairs, focus) {
  const rows = new Map()
  function post(id, sold, bought, n) {
    const row = rows.get(id) ?? {id, sold:0, bought:0, trades:0, net:0}
    row.sold += sold
    row.bought += bought
    row.trades += n
    row.net = row.sold - row.bought
    rows.set(id,row)
  }
  for (const [seller,buyer,n,value] of pairs) {
    if (buyer===seller || !n) continue
    if (!focus || seller===focus) post(focus ? buyer : seller,value,0,n)
    if (!focus || buyer===focus) post(focus ? seller : buyer,0,value,n)
  }
  return [...rows.values()].sort((a,b)=>(b.sold+b.bought)-(a.sold+a.bought) || a.id.localeCompare(b.id))
}

export function balanceScope(sales, focus, hours) {
  const labels = ['Estimated at average ware prices', sales?.first != null
    ? clock(sales.first)+'–'+clock(sales.through) : span(hours)]
  const missing = sales?.pairs.reduce((sum, [seller,buyer,,,n]) =>
    sum + (!focus || seller===focus || buyer===focus ? n : 0), 0)
  if (missing) labels.push(format(missing)+(missing===1?' delivery':' deliveries')+' excluded for missing prices')
  if (sales?.gap) labels.push('Incomplete records')
  return labels.join(' · ')
}

export function demand(stock, focus) {
  const rows = new Map()
  for (const [owner,id,name,sites,value] of stock) {
    if (focus && focus!==owner) continue
    const row = rows.get(id) ?? {id,name,sites:0,value:0,largest:0}
    row.sites += sites
    row.value += value
    if (value>row.largest) Object.assign(row,{largest:value,owner})
    rows.set(id,row)
  }
  return [...rows.values()].sort((a,b)=>b.value-a.value || a.id.localeCompare(b.id))
}

// Who makes a ware, how many of those lines run and what the waiting ones lack.
export function makers(reading) {
  const found = new Map()
  for (const [id, row] of Object.entries(reading?.owners ?? {})) for (const [ware, {counts, missing}] of Object.entries(row.products)) {
    const made = found.get(ware) ?? found.set(ware, {counts:phases.map(() => 0), missing:{}, owners:[]}).get(ware)
    counts.forEach((n,i) => { made.counts[i] += n })
    for (const [input, n] of Object.entries(missing)) made.missing[input] = (made.missing[input] ?? 0) + n
    made.owners.push({id, counts, total:sum(counts)})
  }
  for (const made of found.values()) {
    made.total = sum(made.counts)
    made.inputs = Object.entries(made.missing).sort(([a,n],[b,m]) => m-n || a.localeCompare(b))
    made.owners.sort((a,b) => b.total-a.total || a.id.localeCompare(b.id))
  }
  return found
}

const plural = (n, one, many = one+'s') => format(n)+' '+(n===1 ? one : many)
const short = n => compact(n).replace(' Cr','')
export const breakdown = (bar, counts, scale) => bar(counts.map((n,i) => [n/scale, tints[i], phases[i]+' '+format(n)]))

export function industryPage(tools, s, view, channel, data) {
  const {el, button, state, render, picked, pick, who, bar, meter, link, links, section, gauge, rows, facts, openProfile, findWare, openPage} = tools
  const label = key => wareLabel(key, s.resources.names)
  const stamp = t => clock(t) + (data.stale ? ' · Stale' : data.time-t>600 ? ' · ' + Math.floor((data.time-t)/60) + ' min ago' : '')
  const more = id => [link('Its shortages', () => openPage('supply', id), 'shortages/'+id), link('Faction profile', () => openProfile(id), 'profile/'+id)]
  const muted = text => el('span','muted',text)
  if (view === 'factories') {
    const f = s.factories
    if (!f && (!data.resourceFeed || data.collection?.available === false)) {
      return {title:'No factory survey',lines:['Live factory readings require the 1.16 bridge and its collection channel. Shortages are available separately.'],rows:[]}
    }
    if (!f) return {title: 'Surveying factories', lines: ['The first full survey takes a few game minutes. Shortages are available separately.'], rows: []}
    const all = factories(f, '', s.resources.names, state.factoryRank)
    const list = channel ? all.filter(p => p.id === channel) : all
    const combined = phases.map((_,i) => sum(all.map(p => p.counts[i])))
    const totalLines = sum(combined), [active, waiting] = combined
    // Compare faction sizes on one scale, even when the list is filtered.
    const largest = Math.max(1, ...all.map(p => p.total))
    // Only the save identifies a specific missing input per module. During
    // play X4 flags inputs at the station, which can serve multiple lines.
    const saved = f.source === 'save'
    const common = inputShortages(all.flatMap(p => p.products))[0]
    // Running and waiting always show. A different status gets the third column when the list is sorted by it.
    const special = ['full','paused','other'].includes(state.factoryRank) ? phaseKeys.indexOf(state.factoryRank) : 1
    const id = picked('factories', list.map(p => p.id), channel)
    const open = list.find(p => p.id === id)
    const legend = el('span','key',...phases.map((name,i) => {
      const dot = el('i')
      dot.style.background = tints[i]
      return el('span','',dot,name+' '+format(combined[i]))
    }))
    const own = p => inputShortages(p.products)
    function detail(p) {
      const inputs = own(p), input = inputs.find(x => x.ware === state.factoryInput) ?? inputs[0], count = p.counts[1]
      const top = [el('p','kicker',who(p.id)), el('h1','',count ? format(count)+' of '+plural(p.total,'line')+(count===1?' is':' are')+' waiting' : 'No lines waiting for inputs'),
        el('p','text',plural(p.sites,'site')+' · '+p.counts.map((n,i)=>i!==1 && n && format(n)+' '+shortLabels[i]).filter(Boolean).join(' · '))]
      if (!input) return {top, rest:[count ? el('p','text','No specific input shortage reported for the waiting lines.') : null, links(more(p.id))]}
      const {ware, total} = input, source = p.products.find(x => x.ware === ware)?.counts
      const uses = [...input.uses].sort((a,b) => b.count-a.count || a.title.localeCompare(b.title))
      if (uses.length > 5) {
        const rest = uses.splice(4)
        uses.push({title:plural(rest.length,'other product'), count:sum(rest.map(x => x.count))})
      }
      const buyers = link('Stations short of it', () => findWare(p.id,ware,label(ware)), 'buyers/'+p.id+'/'+ware)
      const others = inputs.filter(x => x !== input)
      return {top, rest:[
        el('section','focus',el('p','text',input === inputs[0] ? 'Biggest problem' : 'Also short'),el('h2','',label(ware)),
          el('p','text',saved ? plural(total,'waiting line')+(total===1?' is':' are')+' missing it:' : 'Short at sites with '+plural(total,'waiting line')+':'),
          rows(...uses.map(x => gauge(x.title,x.count/uses[0].count,format(x.count),tints[1]))),
          el('p','text',source ? 'Own '+label(ware)+' lines: '+format(source[0])+' of '+format(sum(source))+' running.' : 'No lines of its own make this.'),
          links(buyers, more(p.id))),
        others.length ? section(input === inputs[0] ? 'Next in line' : 'Other inputs', rows(...others.slice(0,8).map(x =>
          gauge(label(x.ware),x.total/inputs[0].total,format(x.total),'#8a7443',() => {state.factoryInput = x.ware; render()},'input/'+x.ware))),
          el('p','fine',saved ? 'Waiting lines missing each input. A line can be counted under more than one.'
            : 'Waiting lines at sites short of each input. A line can be counted under more than one.')) : null]}
    }
    const shown = open && detail(open)
    return {scope: (saved ? 'From save ' : 'Factory survey ') + stamp(f.time),
      title: totalLines ? format(active)+' of '+format(totalLines)+' factory lines '+(totalLines===1?'is':'are')+' running' : 'No production lines recorded',
      lines: totalLines ? [common ? label(common.ware)+' is the most common gap. '+format(common.total)+' of '+plural(waiting,'waiting line')+
        (saved ? ' lack it.' : ' are at sites short of it.') : waiting ? plural(waiting,'line')+' wait for inputs.' : 'No lines wait for inputs.'] : [],
      extra: totalLines ? [breakdown(bar,combined,totalLines), legend] : [],
      none: channel ? 'No production lines recorded for this faction.' : null,
      about: ['The bar at the top covers all production lines. Faction bars share one scale. The longest one stands for '+format(largest)+' lines.',
        'Each production module counts once, including recyclers that alternate between two products. Paused lines are counted separately even if they still report an earlier state.',
        'A live survey matches station shortages to ingredients. It cannot tell which shortage stopped a particular line. The same line may appear under several inputs.'],
      ...shown, focus: id,
      columns: [{name:'Faction',width:'minmax(0,1.5fr)',cls:'name'},{name:'Factory lines',width:'minmax(0,1.6fr)',cls:'bar'},{name:'Running',width:'6.2rem',cls:'val r'},
        {name:special===1?'Waiting':phases[special],width:'5rem',cls:'r'},{name:'Most often short of',width:'minmax(10rem,1.25fr)',cls:'wrap'},{name:'Shortfall, Cr',width:'6.4rem',cls:'r opt'}],
      rows: list.map(p => {
        const [input] = own(p), gap = s.powers[p.id]?.short, recycler = p.products.find(x => recyclers.has(x.ware))
        return {key:'industry/'+p.id, open:p.id===id, pick:() => {state.factoryInput = null; pick('factories',p.id,p.id===id)},
          cells:[who(p.id),breakdown(bar,p.counts,largest),format(p.counts[0])+' of '+format(p.total),p.counts[special] ? format(p.counts[special]) : muted('0'),
            input ? [label(input.ware)+' ',muted('· '+format(input.total))] : muted('–'),gap?.credits ? short(gap.credits) : muted('None')],
          note: p.counts[1] ? format(p.counts[1])+' waiting'+(input ? ', most often for '+label(input.ware) : '') : recycler ? recycler.title : 'None waiting',
          title: recycler?.title}
      })}
  }

  const r=s.resources, sort=state.resourceRank ?? 0
  const scrap=r.wares.indexOf('scrapmetal')
  const list = Object.entries(r.owners).filter(([id])=>!channel || id===channel)
    .map(([id,p])=>({id, p, now:totals(p.rates,r.volumes), before:totals(p.previous,r.volumes)}))
    .sort((a,b)=>(b.now?.[sort] ?? -1)-(a.now?.[sort] ?? -1) || a.id.localeCompare(b.id))
  const max=groups.map((_,i)=>Math.max(1,...list.map(v=>v.now?.[i] ?? 0)))
  const ready=r.state==='ready', previous=list.some(v=>v.before)
  const id=picked('resources',list.map(v=>v.id),channel), open=list.find(v=>v.id===id)
  const gapsOf=p=>p.gaps.map(([n,units],i)=> n ? {i,n,units} : null).filter(Boolean).sort((a,b)=>b.n-a.n)
  const recycles=({id,p})=>!!(p.rates?.[scrap]>0 || p.gaps[scrap]?.[0] || [...recyclers.keys()].some(key=>s.factories?.owners[id]?.products[key]))
  const basis=v=>v.now ? v.before ? 'Period average' : v.p.skipped ? 'Partial survey' : 'Latest survey' : 'No current reading'
  const summary=ready ? 'Energy in cells an hour, solids and gases in cubic metres an hour.' :
    r.state==='off' ? 'Enable Survey industrial resource use in the X4 extension settings.' :
    r.state==='unsupported' ? 'The installed bridge cannot read operating rates.' :
    r.state==='stale' ? 'The last survey is too old for current rates.' : 'Waiting for a complete survey. Station stock gaps can appear sooner.'
  function detail(v) {
    const {p,now} = v, recycling = recycles(v)
    const lines=r.wares.flatMap((w,i)=>{
      const [n,units]=p.gaps[i]
      if (i===scrap && !recycling && !p.previous?.[i]) return []
      const d=now ? difference(p.rates[i],p.previous?.[i]) : ''
      return [[label(w), now ? format(p.rates[i])+' an hour'+(d ? ' ('+d+')' : '') : 'No reading',
        n ? el('small','warn',format(units)+' units short at '+plural(n,'site')) : null]]
    })
    return {top:[el('p','kicker',who(v.id)),el('h1','','Raw material use'),el('p','text',basis(v)+(recycling ? '. It recycles scrap.' : '.'))],
      rest:[section('Used',facts(lines)),
        now ? section('Energy',facts([['Energy Cells produced',format(p.produced)+' an hour'],
          p.skipped ? null : ['Production minus use',format(p.produced-p.rates[0])+' an hour']])) : null,
        v.id==='xenon' ? el('p','fine','Xenon construction demand is excluded.') : null, links(more(v.id))]}
  }
  return {scope: r.finished!=null ? 'Resource survey '+stamp(r.finished) : 'Station operators',
    title: ready ? 'What the factories use' : 'No current rates',
    lines: [summary,ready && previous && 'Changes compare '+span(state.hours)+' with the period before.',
      ready && r.stations && plural(r.stations,'station')+' surveyed'+(r.skipped ? ', '+plural(r.skipped,'site')+' skipped' : '')+'.'],
    about: ['The survey covers operational stations, including sites outside your map. Construction orders, mining and actual trade volumes are outside this comparison. Xenon shipbuilding uses raw materials directly.',
      'Scrap recyclers use Energy Cells and Scrap Metal. Their energy use can be high even with no minerals or gases. Scrap Metal is shown separately from mined inputs.',
      'Each column has its own scale. A change needs two complete periods with comparable station counts. A dash means no reading. Stock gaps include inbound reservations.',
      r.defaults && ready && 'Some ware volumes were unavailable. Using X4 9.00 base volumes.'],
    ...(open && detail(open)), focus: id,
    columns:[{name:'Faction',width:'minmax(0,1.4fr)',cls:'name'},...groups.map(([name],i)=>({name,width:'minmax(0,1fr)',cls:i===sort?'val':'',sorted:sort===i,
      sort:()=>{state.resourceRank=i; render()}})),{name:'Change',width:'5.5rem',cls:'r opt'},{name:'Input short of',width:'minmax(9.8rem,1.2fr)',cls:'wrap'}],
    rows: list.map(v=>{
      const {p,now,before}=v, [gap]=gapsOf(p)
      return {key:'industry/'+v.id, open:v.id===id, pick:()=>pick('resources',v.id,v.id===id),
        cells:[who(v.id),...groups.map(([,,tint],i)=>now ? meter(format(now[i]),now[i]/max[i],tint) : muted('—')),
          now && difference(now[sort],before?.[sort]) || muted('–'),gap ? [label(r.wares[gap.i])+' ',muted('· '+plural(gap.n,'site'))] : muted('None')],
        note:gap ? 'Short of '+label(r.wares[gap.i])+' at '+plural(gap.n,'site') : 'No input gaps flagged', title:recycles(v) ? 'Recycles scrap' : ''}
    }), none:'No input readings for this selection.'}
}
