const paths={
  home:'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z',
  library:'m12 3 10 5-10 5L2 8z M2 12l10 5 10-5 M2 16l10 5 10-5',
  training:'m3 19 5-7 5 3 7-10 M14 5h6v6 M3 4v3 M1.5 5.5h3',
  records:'M3 11a9 9 0 1 1 2 7 M3 5v6h6 M12 7v5l3 2',
  help:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0 M9 9c0-4 6-4 6 0 0 2-3 2-3 5 M12 17v.2',
  pc:'M4 4h16a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1 M8 20h8 M12 16v4',
  adb:'M8 2h8a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2 M11 18h2',
  link:'m10 14 4-4 M9 7l2-2a5.657 5.657 0 0 1 8 8l-2 2 M7 9l-2 2a5.657 5.657 0 0 0 8 8l2-2',
  scan:'M3 8V4a1 1 0 0 1 1-1h4 M16 3h4a1 1 0 0 1 1 1v4 M21 16v4a1 1 0 0 1-1 1h-4 M8 21H4a1 1 0 0 1-1-1v-4 M3 12h18',
  sliders:'M3 6h6m4 0h8M3 12h11m4 0h3M3 18h3m4 0h11 M13 6a2 2 0 1 1-4 0 2 2 0 1 1 4 0 M18 12a2 2 0 1 1-4 0 2 2 0 1 1 4 0 M10 18a2 2 0 1 1-4 0 2 2 0 1 1 4 0',
  close:'M6 6l12 12M18 6 6 18',
  next:'m9 6 6 6-6 6',
  search:'M17 10.5a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0 M16 16l5 5',
  radar:'M19.5 7a9 9 0 1 1-4-3.3 M16 11a4 4 0 1 1-5-3 M12 12l9-9',
  check:'m5 12 4 4L20 5',
  bookmark:'M6 4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v17l-6-4-6 4z',
  open:'M14 4h6v6 M20 4 10 14 M10 5H5a1 1 0 0 0-1 1v13a1 1 0 0 0 1 1h13a1 1 0 0 0 1-1v-5',
  play:'M6 4v16l14-8z',
  stop:'M5 5h14v14H5z',
  folder:'M3 6a1 1 0 0 1 1-1h6l2 2h8a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z M3 10h18',
  shield:'M12 2 3.5 6v6C4 18 9 21 12 22c3-1 8-4 8.5-10V6z M8 12l3 3 5-6',
  chip:'M5 5h14v14H5zM9 9h6v6H9zM8 2v3m8-3v3m-8 14v3m8-3v3M2 8h3m-3 8h3m14-8h3m-3 8h3',
  target:'M20 12a8 8 0 1 1-16 0 8 8 0 1 1 16 0 M12 1v6m0 10v6M1 12h6m10 0h6 M12 12h.01',
  plus:'M5 12h14M12 5v14',
  refresh:'M20 9A8 8 0 1 0 20 15 M20 4v5h-5',
  xiexu:'M4 19l6-12 3 6 2-3 5 9H4z M14 5h4',
  vision:'M2 12s4-7 10-7 10 7 10 7-4 7-10 7-10-7-10-7 M15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0',
  iberia:'M12 5V3M3 14l4 6 5-2 5 2 4-6-9-4z M6 12 8 6h8l2 6 M12 10v8',
  siracusa:'M4 5v14h16V5L12 9z M8 13h8 M8 16h4',
  limit:'M12 2 4 14h6l-1 8 11-13h-7l1-7z',
  delete:'M3 6h18 M6 6l1 15h10l1-15 M10 10v7 M14 10v7 M9 6V3h6v3'
};
export function icon(name,size=18){
 return '<svg aria-hidden="true" viewBox="0 0 24 24" width="'+size+'" height="'+size+'" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="'+(paths[name]||paths.target)+'"/></svg>';
}
export function blueprint(){
 let tiles='';
 for(let a=-3;a<=3;a++)for(let b=-3;b<=3;b++){
   const x=142+(a-b)*34,y=68+(a+b)*17,up=(a===0&&b===0?21:a*b===0&&Math.abs(a+b)===1?9:0);
   tiles+='<g transform="translate('+x+' '+(y-up)+')">'+(up?'<path d="M-32 0v'+up+'l32 16 32-16V0" fill="#d2e8e4"/><path d="M0 16v'+up+'"/>':'')+
   '<path d="M-32 0 0-16 32 0 0 16Z" fill="'+(up===21?'#70bcb1':up?'#c7e6df':'none')+'"/>'+(up?'<circle r="2.3" fill="#388e82"/>':'')+'</g>';
 }
 return '<svg class="blueprint" aria-hidden="true" viewBox="0 0 264 132" fill="none" stroke="#94c9bf" stroke-width=".75">'+tiles+'<g stroke="#379a89"><path d="M89 39V29l12-6m82 0 12 6v10m0 38v10l-12 6m-82 0-12-6V77"/><path d="M142 12v28m0 12v62" stroke-dasharray="2 5"/></g></svg>';
}
