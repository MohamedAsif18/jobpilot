/* Layout-preserving PDF edits. Only replace unambiguous, complete text runs in
   page streams; never white-out old words or rebuild the background. */
'use strict';
importScripts('./resume-vendor/pdf-lib-1.17.1.js');
const canonical = s => s.normalize('NFKC').trim().replace(/^[-*+•‣▪◦–]\s+/, '- ').replace(/\s+/g, ' ');
const specSpace = /[\x00\x09\x0a\x0c\x0d\x20]/;
const delimiter = /[()[\]<>/%{}]/;
const enc = new TextDecoder('windows-1252');
const ext = new Map([...enc.decode(Uint8Array.from({length:256},(_,i)=>i))].map((ch,i)=>[ch,i]));
const fail = msg => { throw new Error(msg); };
const unsupported = 'This PDF stores these bullets in a format JobPilot cannot safely edit. Your original was not changed. Use the editable source document or export a plain PDF.';
function lex(s) {
  const list=[];
  for(let i=0;i<s.length;) {
    const a=i, c=s[i++];
    if(specSpace.test(c))continue;
    if(c==='%'){while(i<s.length&&!/[\r\n]/.test(s[i]))i++;continue;}
    let kind='op', bytes=[];
    if(c==='('){
      kind='str';let depth=1;
      while(i<s.length&&depth){
        const d=s[i++];
        if(d==='\\'){
          const e=s[i++];
          if(e==='\n'||e==='\r'){if(e==='\r'&&s[i]==='\n')i++;continue;}
          if(e&&/[0-7]/.test(e)){
            let n=e;while(n.length<3&&i<s.length&&/[0-7]/.test(s[i]))n+=s[i++];
            bytes.push(parseInt(n,8)&255);continue;
          }
          const mapped={n:10,r:13,t:9,b:8,f:12}[e];
          bytes.push(mapped??(e||'\0').charCodeAt(0));continue;
        }
        if(d==='(')depth++;
        if(d===')')depth--;
        if(depth)bytes.push(d.charCodeAt(0));
      }
      if(depth)fail(unsupported);
    }else if(c==='<'&&s[i]!=='<'){
      kind='str';let h='';
      while(i<s.length&&s[i]!=='>'){if(!specSpace.test(s[i]))h+=s[i];i++;}
      if(i===s.length||!/^[a-f0-9]*$/i.test(h))fail(unsupported);
      i++;if(h.length%2)h+='0';
      for(let j=0;j<h.length;j+=2)bytes.push(parseInt(h.slice(j,j+2),16));
    }else if(c==='<'||c==='>'){
      if(s[i]===c)i++;
    }else if(!delimiter.test(c)||c==='/'){
      while(i<s.length&&!specSpace.test(s[i])&&!delimiter.test(s[i]))i++;
      if(c==='/')kind='name';
    }
    const word=s.slice(a,i);
    if(kind==='op'&&word==='BI')fail(unsupported);
    list.push({a,b:i,kind,word,text:kind==='str'?enc.decode(Uint8Array.from(bytes)):null});
    if(list.length>500000)fail(unsupported);
  }
  return list;
}
function runs(tokens) {
  let block=null;
  const result=[];
  for(let i=0;i<tokens.length;i++){
    const t=tokens[i];
    if(t.kind!=='op')continue;
    if(t.word==='BT'){block=[];continue;}
    if(!block)continue;
    if(t.word==='ET'){
      if(block.length===1&&block[0])result.push(block[0]);
      block=null;continue;
    }
    if(t.word==='Tj')block.push(tokens[i-1]?.kind==='str'?tokens[i-1]:null);
    if(t.word==='TJ')block.push(tokens[i-1]?.word===']'&&tokens[i-2]?.kind==='str'&&tokens[i-3]?.word==='['?tokens[i-2]:null);
    if(t.word==="'"||t.word==='"')block.push(null);
  }
  return result;
}
function encoded(newLine, priorText){
  const prefix=priorText.match(/^\s*([-*+•‣▪◦–])\s+/)?.[1];
  if(!prefix||!newLine.startsWith('- '))fail(unsupported);
  const target=prefix+newLine.slice(1);
  let hex='';
  for(const ch of target){
    if(!ext.has(ch)||/[\p{Cc}\p{Cf}]/u.test(ch))fail('A replacement uses a character not supported by this original font. Try a shorter edit with simpler punctuation, or use the plain PDF.');
    hex+=ext.get(ch).toString(16).padStart(2,'0');
  }
  return '<'+hex+'>';
}
async function patch(bytes,pages){
  const {PDFDocument, PDFName, PDFRef, PDFArray, PDFRawStream, decodePDFRawStream, arrayAsString}=PDFLib;
  const doc=await PDFDocument.load(bytes,{updateMetadata:false,throwOnInvalidObject:true});
  const pdfPages=doc.getPages();
  if(pdfPages.length!==pages.length)fail(unsupported);
  if(['AcroForm','OpenAction','AA','Names','Perms'].some(k=>doc.catalog.has(PDFName.of(k))))fail(unsupported);
  const uses=new Map();
  for(const page of pdfPages){
    const raw=page.node.get(PDFName.of('Contents')), obj=doc.context.lookup(raw);
    for(const ref of (obj instanceof PDFArray?obj.asArray():[raw])){
      const key=ref?.toString();uses.set(key,(uses.get(key)||0)+1);
    }
  }
  for(let i=0;i<pages.length;i++){
    const edits=pages[i];if(!edits.length)continue;
    const node=pdfPages[i].node, ctx=doc.context, contents=PDFName.of('Contents');
    const raw=node.get(contents), val=ctx.lookup(raw);
    const refs=val instanceof PDFArray?val.asArray():[raw];
    const streams=[], wanted=new Map();
    for(const edit of edits){
      if(wanted.has(edit.old))fail(unsupported);
      wanted.set(edit.old,{...edit,matches:[]});
    }
    for(let k=0;k<refs.length;k++){
      const v=ctx.lookup(refs[k]);
      if(!(v instanceof PDFRawStream)||v.getContentsSize()>2500000)fail(unsupported);
      const data=decodePDFRawStream(v).decode();
      if(data.length>3000000)fail(unsupported);
      const source=arrayAsString(data), patches=[];
      streams.push({source,patches});
      for(const t of runs(lex(source))){
        if(!t.text)continue;
        const key=canonical(t.text), w=wanted.get(key);
        if(w)w.matches.push({t,patches});
      }
    }
    for(const w of wanted.values()){
      if(w.matches.length!==1)fail(unsupported);
      const {t,patches}=w.matches[0];
      patches.push({a:t.a,b:t.b,text:encoded(w.new,t.text)});
    }
    for(let k=0;k<streams.length;k++){
      const {source,patches}=streams[k];if(!patches.length)continue;
      let result=source;
      for(const p of patches.sort((a,b)=>b.a-a.a))result=result.slice(0,p.a)+p.text+result.slice(p.b);
      const ref=refs[k];
      // Replace the existing object, not a visible overlay or a second stream.
      if(!(ref instanceof PDFRef)||uses.get(ref.toString())!==1)fail(unsupported);
      ctx.assign(ref,ctx.flateStream(Uint8Array.from(result,c=>c.charCodeAt(0))));
    }
    node.set(contents,val instanceof PDFArray?ctx.obj(refs):refs[0]);
  }
  return await doc.save({useObjectStreams:false,addDefaultPage:false,updateFieldAppearances:false});
}
self.onmessage=async({data})=>{
  try{
    const result=await patch(data.bytes,data.pages);
    self.postMessage({result},[result.buffer]);
  }catch(e){self.postMessage({error:e instanceof Error&&/^(This PDF|A replacement)/.test(e.message)?e.message:unsupported});}
};
