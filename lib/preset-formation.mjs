// 整备末的阵型快照。升本时机、精锐化、实际供层和通关另行统计。
// 核心按不同干员名计数。除远见外，核心都必须在场。
const rules = {
  court: {
    text: '灵巧激活，四人同场，佩佩居中、凛御银灰在后，阿米娅和 Mon3tr 均覆盖佩佩',
    test: ({has,layout}) => has('佩佩') && has('凛御银灰') && has('阿米娅') && has('Mon3tr') &&
      layout?.full === true && layout.center === '佩佩' && layout.behind === '凛御银灰'
  },
  xiexu: {
    text: '叙拉古和谢拉格激活，角峰与至少一名叙拉古核心同场',
    test: ({has,on,cores}) => on('kjeragShip') && has('角峰') && cores >= 2
  },
  sargon: {
    text: '萨尔贡和迅捷激活，至少两名核心同场，其中有鸿雪或佩佩',
    test: ({has,on,cores}) => on('swiftShip') && cores >= 2 && (has('鸿雪') || has('佩佩'))
  },
  leithanien: {
    text: '莱塔尼亚激活且至少两名核心同场，另有精准或灵巧激活，或已达六莱档',
    test: ({on,cores}) => cores >= 2 && (on('preciShip') || on('skillfulShip') || on('lethaniaShip',6))
  },
  vision: {
    text: '远见激活，场上和手牌合计至少两名不同远见核心',
    test: ({cores}) => cores >= 2
  },
  siracusa: {
    text: '叙拉古激活，拉普兰德、复奏、奥斯塔中至少两人同场',
    test: ({has}) => ['拉普兰德','复奏','奥斯塔'].filter(has).length >= 2
  },
  kjerag: {
    text: '谢拉格激活，至少两名核心同场，其中有角峰或雪猎',
    test: ({has,cores}) => cores >= 2 && (has('角峰') || has('雪猎'))
  },
  ursus: {
    text: '乌萨斯和谢拉格激活，至少两名乌萨斯核心同场',
    test: ({on,cores}) => on('kjeragShip') && cores >= 2
  },
  precision: {
    text: '精准和叙拉古激活，伺夜在场',
    test: ({has,on}) => on('siracusaShip') && has('伺夜')
  },
  assist: {
    text: '助力和灵巧激活，帕拉斯在场',
    test: ({has,on}) => on('skillfulShip') && has('帕拉斯')
  },
  victoria: {
    text: '维多利亚达六人档，涤火杰西卡在场，坚守、灵巧及迅捷或奥术均达两人档',
    test: ({has,on}) => on('victoriaShip',6) && has('涤火杰西卡') && on('steadShip',2) &&
      on('skillfulShip',2) && (on('swiftShip',2) || on('arcaneShip',2))
  },
  iberia: {
    text: '伊比利亚和奥术激活，棘刺在场',
    test: ({has,on}) => on('arcaneShip') && has('棘刺')
  },
  yan: {
    text: '炎激活，至少两名炎核心同场',
    test: ({cores}) => cores >= 2
  }
};

export const definitions = Object.freeze(Object.fromEntries(
  Object.entries(rules).map(([id,rule]) => [id,rule.text])
));

export function formation(style,ps,layout) {
  if (style.id === 'meter' || style.id === 'limit') return false;
  if (!Object.hasOwn(rules,style.id)) throw Error('缺少流派成型判据 '+style.id);
  // 使用引擎的生效状态与人数档位，保留转职、调和等效果。
  const on = (id,min=0) => ps.bonds[id]?.active === true && (min === 0 || ps.bonds[id].count >= min);
  if (!on(style.main)) return false;
  const members = new Set();
  function collect(pieces) {
    for (const piece of pieces) {
      if (piece?.kind === 'chess') members.add(ps.gd.chess(piece.id).name);
    }
  }
  collect(ps.board.values());
  if (style.id === 'vision') collect(ps.hand);
  const has = name => members.has(name);
  const cores = style.core.filter(has).length;
  return rules[style.id].test({has,on,cores,layout});
}
