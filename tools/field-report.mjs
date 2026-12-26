import {createHash} from 'node:crypto';
import {lstatSync, readFileSync, realpathSync} from 'node:fs';
import {isAbsolute, join, relative, sep} from 'node:path';
import {pathToFileURL} from 'node:url';
import {crc32} from 'node:zlib';

const text = v => typeof v === 'string' && v.trim().length > 0;
const object = v => v !== null && typeof v === 'object' && !Array.isArray(v);
const integer = v => Number.isSafeInteger(v) && v >= 0;
const rate = (n,d) => d ? n/d : null;

function read(root,name) {
  if (/^[\\/]|[:\0]|(^|[\\/])\.\.([\\/]|$)/.test(name)) throw Error('路径越界');
  const file=realpathSync(join(root,name));
  const rel=relative(root,file);
  if (isAbsolute(rel) || rel.split(sep)[0]==='..') throw Error('路径越界');
  const info=lstatSync(join(root,name));
  if (!info.isFile() || info.nlink!==1) throw Error('仅接受无链接的普通文件');
  return readFileSync(file);
}

export function records(root,name,accept) {
  const ids=new Set();
  read(root,name).toString('utf8').replace(/^\uFEFF/,'').split('\n').forEach((line,i)=>{
    if (!line.trim()) return;
    try {
      const row=JSON.parse(line);
      if (!text(row?.id) || !text(row.scene)) throw Error('缺少 id 或 scene');
      if (ids.has(row.id)) throw Error('重复 id');
      ids.add(row.id);
      accept(row);
    } catch(e) {
      throw Error(name+' 第 '+(i+1)+' 行，'+(e instanceof SyntaxError?'JSON 无效':e.message));
    }
  });
}

export function verifyFrameFields({file,sha256,capturedAt,width,height}) {
  if (!text(file) || !/\.png$/i.test(file)) throw Error('需要 PNG 相对路径');
  if (!text(capturedAt) || !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)$/.test(capturedAt)
    || !Number.isFinite(Date.parse(capturedAt))) throw Error('采集时间无效');
  if (!text(sha256) || !/^[a-f0-9]{64}$/.test(sha256)) throw Error('截图 SHA-256 无效');
  if (!integer(width) || !integer(height) || !width || !height) throw Error('截图尺寸无效');
}

export function verifyFrame(root,frame) {
  verifyFrameFields(frame);
  const {file,sha256,width,height}=frame;
  const png=read(root,file);
  if (createHash('sha256').update(png).digest('hex')!==sha256) throw Error('截图 SHA-256 校验失败');
  if (png.subarray(0,16).toString('hex')!=='89504e470d0a1a0a0000000d49484452'
    || png.length<45 || png.readUInt32BE(16)!==width || png.readUInt32BE(20)!==height)
    throw Error('PNG 文件头或尺寸无效');
  let data=false;
  for (let pos=8;pos+12<=png.length;) {
    const end=pos+8+png.readUInt32BE(pos);
    if (end+4>png.length || crc32(png.subarray(pos+4,end))!==png.readUInt32BE(end)) throw Error('PNG 数据损坏');
    const type=png.toString('ascii',pos+4,pos+8);
    if (type==='IDAT' && end>pos+8) data=true;
    if (type==='IEND' && end===pos+8 && end+4===png.length && data) return png;
    pos=end+4;
  }
  throw Error('PNG 数据不完整');
}

const labelFields=new Set(['id','scene','round','hp','shop','bonds','outcome','matchId']);
export function verifyLabel(row) {
  if (!object(row) || !text(row.id) || !text(row.scene)) throw Error('缺少 id 或 scene');
  if (Object.keys(row).some(k=>!labelFields.has(k) || row[k]===undefined)) throw Error('标注字段无效');
  const {round,hp,shop,bonds,outcome,matchId}=row;
  if (round!==undefined && (!integer(round) || round<1 || round>15)) throw Error('回合无效');
  if ([hp,shop].some(v=>v!==undefined && !integer(v))) throw Error('生命或商店等级无效');
  if (bonds!==undefined && (!object(bonds) || Object.entries(bonds).some(([key,n])=>!/\p{Script=Han}/u.test(key) || !integer(n))))
    throw Error('盟约标注无效');
  if (outcome!==undefined && !['loss','main','hidden'].includes(outcome)) throw Error('结局无效');
  if (matchId!==undefined && !text(matchId)) throw Error('对局编号无效');
}

// A row is a screenshot, never a game. Only human-labeled rows count toward scene agreement.
export function fieldReport(sessionDir) {
  const root=realpathSync(sessionDir);
  const scenes=new Map(), hashes=new Set(), groups=new Map();
  let labeled=0, agreed=0;
  records(root,'frames.jsonl',frame=>{
    verifyFrame(root,frame);
    scenes.set(frame.id,frame.scene);
    hashes.add(frame.sha256);
  });
  if (lstatSync(join(root,'labels.jsonl'),{throwIfNoEntry:false})) {
    records(root,'labels.jsonl',label=>{
      if (!scenes.has(label.id)) throw Error('标注没有对应截图');
      verifyLabel(label);
      const scene=label.scene;
      const group=groups.get(scene) ?? {labeled:0,agreed:0};
      labeled++; group.labeled++;
      if (scenes.get(label.id)===scene) {agreed++; group.agreed++;}
      group.sceneAgreement=group.agreed/group.labeled;
      groups.set(scene,group);
    });
  }
  return {source:'field-screenshots',frames:scenes.size,uniqueScreens:hashes.size,
    labeled,labelRate:rate(labeled,scenes.size),agreed,sceneAgreement:rate(agreed,labeled),
    byScene:Object.fromEntries(groups)};
}

if (process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href) {
  try {
    if (process.argv.length!==3) throw Error('用法  node tools/field-report.mjs <sessionDir>');
    console.log(JSON.stringify(fieldReport(process.argv[2]),null,2));
  } catch(e) {
    console.error(e.message);
    process.exitCode=1;
  }
}
