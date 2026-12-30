export const intents = { 研究背景: '#2366c4', 方法采用: '#087953', 结果对比: '#b54c08' }

export const layers = [
  {
    id: 'keyword',
    name: { 'zh-CN': '关键词', en: 'Keywords' },
    color: '#50dfc2',
  },
  { id: 'paper', name: { 'zh-CN': '论文', en: 'Papers' }, color: '#6aaaff' },
  { id: 'author', name: { 'zh-CN': '作者', en: 'Authors' }, color: '#ffb86c' },
]

export function indexPapers({ papers, names }) {
  const ids = Object.keys(papers)
  for (const id of ids) {
    const p = papers[id]
    p.incoming = []
    p.search = [
      p.title,
      id,
      ...p.author.map((x) => names[x]),
      ...p.keyword.map((x) => names[x]),
    ]
      .join(' ')
      .toLowerCase()
  }
  for (const id of ids)
    for (const ref of papers[id].refs) papers[ref].incoming.push(id)
  const byCitations = (a, b) =>
    papers[b].incoming.length - papers[a].incoming.length
  for (const id of ids) {
    papers[id].refs.sort(byCitations)
    papers[id].incoming.sort(byCitations)
  }
  return ids
}

export function buildGraph({ papers, names, center: origin }, center, extra, direction = '', purpose = '') {
  const root = papers[center]
  const refs = direction === 'incoming' ? [] : root.refs.filter(id =>
    !purpose || papers[id].uses?.some(u => u.name === purpose))
  const incoming = direction === 'refs' || purpose ? [] : root.incoming
  const ids = [...new Set([center, ...refs.slice(0, 6), ...incoming, ...refs])].slice(0, 13)
  const nodes = [],
    relations = []
  function add(id, layer, label) {
    const node = { id, layer, label, groups: { kind: layer } }
    if (papers[id]?.source_tier) {
      node.source_tier = papers[id].source_tier
      node.evidence_level = papers[id].evidence_level
    }
    nodes.push(node)
  }
  for (const id of ids) {
    const title = papers[id].title
    add(id, 'paper', title.split(':')[0].slice(0, 32))
    for (const target of papers[id].refs) {
      if (ids.includes(target))
        relations.push({ source: id, target, type: id === origin
          ? purpose || papers[target].uses?.[0]?.name || '引用' : '引用' })
    }
  }

  for (const layer of ['keyword', 'author']) {
    // Cover each paper first, then prioritize shared nodes within the displayed set.
    const lists = ids.map((id) => papers[id][layer])
    const counts = new Map()
    for (const key of lists.flat()) counts.set(key, (counts.get(key) || 0) + 1)
    const ranked = [...counts.keys()].sort(
      (a, b) => counts.get(b) - counts.get(a),
    )
    const keys = new Set(
      lists
        .filter((l) => l.length)
        .map((l) => ranked.find((k) => l.includes(k))),
    )
    for (const key of ranked) {
      if (keys.size >= (layer === 'author' ? 22 : 18)) break
      keys.add(key)
    }
    if (counts.has(extra)) keys.add(extra)
    for (const key of keys) add(key, layer, names[key])
    const pairs = new Map()
    for (const id of ids) {
      const list = papers[id][layer].filter((k) => keys.has(k)).sort()
      for (const [i, key] of list.entries()) {
        relations.push(
          layer === 'author'
            ? { source: key, target: id, type: '撰写' }
            : { source: id, target: key, type: '主题' },
        )
        // One undirected pair per co-occurrence, weighted by shared papers.
        for (const target of list.slice(i + 1)) {
          const pair = JSON.stringify([key, target])
          if (!pairs.has(pair))
            pairs.set(pair, {
              source: key,
              target,
              type: layer === 'author' ? '合作' : '共现',
              weight: 0,
            })
          pairs.get(pair).weight++
        }
      }
    }
    relations.push(...pairs.values())
  }
  return {
    version: 2,
    layers: layers.map(({ id, name }) => ({ id, name, grouping: 'kind' })),
    groupings: [
      { id: 'kind', name: { 'zh-CN': '类别', en: 'Category' }, groups: layers },
    ],
    nodes,
    relations,
  }
}
