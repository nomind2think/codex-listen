// 只读 EPUB 的目录、书目和正文。图片、字体及其他资源不解压，也不加载外部链接。
async function importBook(file) {
  if (!/\.(txt|epub)$/i.test(file.name)) throw Error('请选择 EPUB 或 TXT 文件。');
  if (file.size > 100 * 1024 * 1024) throw Error('请选择 100 MB 以内的书籍。');
  const bytes = new Uint8Array(await file.arrayBuffer());
  const chapters = [], parts = [];
  let title = file.name.replace(/\.[^.]+$/, '');
  function chapter(name, lines) {
    const start = parts.length;
    for (let line of lines) {
      line = line.trim();
      // 长段落优先按句子拆分，断点、翻页和预读均以这个长度受限的片段为单位。
      while (line.length > 240) {
        const prefix = line.slice(0, 240);
        const cut = Math.max(prefix.lastIndexOf('。'), prefix.lastIndexOf('！'), prefix.lastIndexOf('？'),
          prefix.lastIndexOf('；'), prefix.lastIndexOf('. '), prefix.lastIndexOf('，'), prefix.lastIndexOf(' '));
        const end = cut >= 90 ? cut + 1 : /[\ud800-\udbff]$/.test(prefix) ? 239 : 240;
        parts.push(line.slice(0, end));
        line = line.slice(end).trimStart();
      }
      if (line) parts.push(line);
      if (parts.length > 200000) throw Error('段落太多，请分卷导入。');
    }
    if (parts.length > start) chapters.push({name:name || '第 ' + (chapters.length+1) + ' 章', start});
  }
  if (/\.txt$/i.test(file.name)) {
    let text;
    try { text = new TextDecoder('utf-8',{fatal:true}).decode(bytes); }
    catch { text = new TextDecoder('gb18030').decode(bytes); }
    let lines = [], name = title;
    for (const [line] of text.matchAll(/[^\n\r]+/g)) {
      if (line.length <= 80 && /^\s*(?:第[零〇一二三四五六七八九十百千万两\d]+[卷章节回部篇]|chapter\s+\d+\b)/i.test(line)) {
        chapter(name, lines);
        lines = [];
        name = line.trim();
      }
      if (line.trim()) lines.push(line);
      if (lines.length>200000) throw Error('段落太多，请分卷导入。');
    }
    chapter(name, lines);
  } else {
    const read = epubArchive(bytes);
    function xml(data) {
      const doc = new DOMParser().parseFromString(data,'application/xml');
      if (doc.querySelector('parsererror')) throw Error('EPUB 书目信息损坏。');
      return doc;
    }
    const container = xml(await read('META-INF/container.xml'));
    const path = container.querySelector('rootfile')?.getAttribute('full-path');
    if (!path) throw Error('找不到 EPUB 书目。');
    const opf = xml(await read(path));
    title = opf.getElementsByTagNameNS('*','title')[0]?.textContent.trim() || title;
    const manifest = new Map([...opf.querySelectorAll('manifest > item')].map(item=>[item.id,item]));
    const relative = (base, href) => decodeURIComponent(new URL(href, new URL(base,'https://epub.invalid/')).pathname.slice(1));
    const labels = new Map();
    // 目录文件只提供标题。实际阅读顺序由 OPF spine 决定。
    const toc = [...manifest.values()].find(item=>item.getAttribute('properties')?.split(/\s+/).includes('nav'))
      || manifest.get(opf.querySelector('spine')?.getAttribute('toc'));
    if (toc) {
      const navPath = relative(path,toc.getAttribute('href'));
      const contents = await read(navPath,true);
      if (contents) {
        const nav = document.createElement('template');
        nav.innerHTML = contents;
        for (const link of nav.content.querySelectorAll('nav a[href],navpoint > content[src]')) {
          const key = relative(navPath,link.getAttribute('href') || link.getAttribute('src'));
          const name = link.localName==='a' ? link.textContent : link.parentElement.querySelector('navlabel')?.textContent;
          if (name && !labels.has(key)) labels.set(key,name.trim());
        }
      }
    }
    for (const ref of opf.querySelectorAll('spine > itemref')) {
      const item = manifest.get(ref.getAttribute('idref'));
      if (!item || item===toc || ref.getAttribute('linear')==='no' || !/html/.test(item.getAttribute('media-type'))) continue;
      const key = relative(path,item.getAttribute('href'));
      // template 内容始终留在惰性文档内。只取纯文本，绝不把书中的节点挂到播放器页面。
      const template = document.createElement('template');
      template.innerHTML = await read(key);
      const root = template.content;
      const heading = root.querySelector('h1,h2,h3,h4')?.textContent.trim();
      const name = labels.get(key) || heading || root.querySelector('title')?.textContent.trim();
      root.querySelectorAll('script,style,svg,math,title,noscript,iframe,rt,rp,nav,[hidden],[aria-hidden="true"]').forEach(el=>el.remove());
      for (const el of root.querySelectorAll('h1,h2,h3,h4,h5,h6,p,div,section,article,li,blockquote,br,tr,td,hr')) {
        el.before('\0');
        el.after('\0');
      }
      chapter(name,root.textContent.split(/\0+/).map(t=>t.replace(/\s+/g,' ')));
    }
  }
  if (!parts.length) throw Error('没有可朗读的文字，请使用无加密的文字版书籍。');
  const digest = await crypto.subtle.digest('SHA-256',bytes);
  const id = Array.from(new Uint8Array(digest),v=>v.toString(16).padStart(2,'0')).join('');
  return {id,title,chapters,parts};
}

// EPUB 常用 ZIP 的 stored 和 deflate 两种压缩方式。按中央目录定位，限制实际解压量。
function epubArchive(bytes) {
  const view = new DataView(bytes.buffer);
  const u16 = offset=>view.getUint16(offset,true);
  const u32 = offset=>view.getUint32(offset,true);
  const entries = new Map(), utf8 = new TextDecoder();
  let end = bytes.length-22;
  while (end>=0 && bytes.length-end<=65557 && u32(end)!==0x06054b50) end--;
  if (end<0 || bytes.length-end>65557) throw Error('无法识别 EPUB，请检查文件是否损坏。');
  let pos = u32(end+16);
  for (let i=0;i<u16(end+10);i++) {
    if (u32(pos)!==0x02014b50) throw Error('EPUB 文件目录损坏。');
    const length = u16(pos+28);
    const name = utf8.decode(bytes.subarray(pos+46,pos+46+length));
    entries.set(name,pos);
    pos += 46+length+u16(pos+30)+u16(pos+32);
  }
  let remaining = 40*1024*1024;
  return async function read(name, optional=false) {
    const entry = entries.get(name);
    if (entry===undefined && optional) return '';
    if (entry===undefined) throw Error('EPUB 缺少书目或正文文件。');
    const method = u16(entry+10), local = u32(entry+42), size = u32(entry+24);
    if (u16(entry+8)&1 || ![0,8].includes(method)) throw Error('不支持加密或特殊压缩的 EPUB。');
    if (u32(local)!==0x04034b50 || size>remaining) throw Error('EPUB 正文过大或文件损坏。');
    const start = local+30+u16(local+26)+u16(local+28);
    let stream = new Blob([bytes.subarray(start,start+u32(entry+20))]).stream();
    if (method===8) stream = stream.pipeThrough(new DecompressionStream('deflate-raw'));
    const data = new Uint8Array(size);
    let written = 0;
    for await (const chunk of stream) {
      data.set(chunk,written);
      written += chunk.length;
    }
    if (written!==size) throw Error('EPUB 章节不完整。');
    remaining -= size;
    return utf8.decode(data);
  };
}
