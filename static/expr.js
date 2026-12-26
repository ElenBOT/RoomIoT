/* t49u/t51u — RoomExpr: a small, safe expression language for highlight rules.
   Real tokenizer → recursive-descent parser → AST interpreter.  No eval, no
   new Function, no property access, no loops; only whitelisted functions.

   Forms
     (a) one expression          feels_like > 28 and hum > 60
     (b) statements              x = temp - 0.5
                                 if x > 30 or (temp > 28 and hum > 70):
                                     return true
                                 elif hum > 80: return true
                                 else:
                                     return false
         braces work too:        if (temp > 30) { return true } else { return false }
   No return in (b) = false.  A missing sensor reading (null / NaN) = "not matching".

   Time (t51u).  Every time must carry a unit:  300s  5min  5m  2h  15 hr  1d
     duration(c)            length of the stretch of c (true readings, short breaks allowed
                            by MERGE_GAP / MAX_EXCEPTIONS) that contains "now"; 0 outside
                            a stretch.  The whole stretch gets the same value, so
                            duration(temp > 25) >= 10min  shades the whole 10+ minute stretch.
     delta(x, time)         x now − x one `time` ago
     min_over / max_over / avg_over / std_over / sum_over (x, time)   over the last `time`
   Per-rule settings, written at the top of the rule text (constants only):
     MERGE_GAP = 5min       a break shorter than this does not end a stretch   (default 0min)
     MAX_EXCEPTIONS = 2     up to n false readings per stretch are tolerated   (default 0)
   Time functions never reach across a real data gap (spacing > 3× its neighbours).
   Rules that use none of duration / delta / *_over run on the original t49u row
   interpreter, unchanged. */
(function(global){
"use strict";

const LIMITS={src:4000, depth:60, steps:5000, memo:240, seriesMaxSteps:6e8};
const KW=new Set(["if","elif","else","return","and","or","not","true","false"]);
const CONSTS={pi:Math.PI, e:Math.E, true:true, false:false, inf:Infinity};
const FUNCS={
  exp:[1,1,Math.exp], log:[1,2,(x,b)=>b===undefined?Math.log(x):Math.log(x)/Math.log(b)], ln:[1,1,Math.log],
  log10:[1,1,Math.log10], sqrt:[1,1,Math.sqrt], abs:[1,1,Math.abs],
  sin:[1,1,Math.sin], cos:[1,1,Math.cos], tan:[1,1,Math.tan],
  min:[1,16,(...a)=>Math.min(...a)], max:[1,16,(...a)=>Math.max(...a)],
  round:[1,2,(x,d)=>{ if(d===undefined) return Math.round(x); const k=Math.pow(10,Math.trunc(d)); return Math.round(x*k)/k; }],
  floor:[1,1,Math.floor], ceil:[1,1,Math.ceil], pow:[2,2,Math.pow]
};
/* time-aware functions: [min args, max args, arg kinds]  s = a series (evaluated at other moments), t = a time */
const SFUNCS={
  duration:[1,1,"s"], delta:[2,2,"st"],
  min_over:[2,2,"st"], max_over:[2,2,"st"], avg_over:[2,2,"st"], std_over:[2,2,"st"], sum_over:[2,2,"st"]
};
/* time units → seconds */
const UNITS={s:1, sec:1, secs:1, second:1, seconds:1, m:60, min:60, mins:60, minute:60, minutes:60,
  h:3600, hr:3600, hrs:3600, hour:3600, hours:3600, d:86400, day:86400, days:86400};
/* per-rule settings (assigned once, at the top of the rule, to a constant) */
const GLOBALS={MERGE_GAP:"t", MAX_EXCEPTIONS:"n"};
for(const o of [CONSTS,FUNCS,SFUNCS,UNITS,GLOBALS]) Object.setPrototypeOf(o,null);
const has=(o,k)=>Object.prototype.hasOwnProperty.call(o,k);

const MSG={
  en:{
    badChar:"unexpected character '{0}'", badNum:"bad number '{0}'", tooLong:"expression is too long",
    expect:"expected {0}", unexpected:"unexpected {0}", unknownVar:"unknown variable '{0}'",
    didYou:"did you mean {0}?", unknownFn:"unknown function '{0}'", notFn:"'{0}' is not a function",
    arity:"{0}() takes {1} argument(s)", assignRO:"cannot assign to '{0}'", empty:"empty rule",
    indent:"expected an indented block", badIndent:"unexpected indent", dedent:"indentation does not match",
    deep:"expression is nested too deeply", steps:"too many steps (limit {0})", unset:"'{0}' is used before it is set",
    bareExpr:"a statement must be 'return …', 'name = …' or 'if …'", eof:"end of rule",
    afterIf:"':' or '{' after the if condition", eol:"end of line or ';'", var:"a variable name",
    badUnit:"unknown time unit '{0}' — use s, min, h or d",
    needUnit:"a time needs a unit — write {0} (units: s, min, h, d)",
    timeNum:"{0}() needs a time with a unit, like 5min, 300s or 2h",
    mixTime:"a time (5min) and a plain number can't be added, subtracted or compared — give the number a unit",
    timeMul:"times can only be multiplied or divided by a plain number (10min * 2, 1h / 4, 1h / 10min)",
    mathTime:"{0}() works on plain numbers, not times",
    localType:"'{0}' is used for both a time and a plain number",
    globalTop:"{0} must be set once, at the top level of the rule (not inside an if)",
    globalDup:"{0} is set twice", globalConst:"{0} must be a constant (numbers and units only)",
    gapType:"MERGE_GAP must be a time with a unit, e.g. MERGE_GAP = 5min",
    excType:"MAX_EXCEPTIONS must be a whole number ≥ 0, e.g. MAX_EXCEPTIONS = 2",
    globalCase:"settings are upper-case: {0}",
    timeVar:"'{0}' is set inside an if, so it has no value at other moments — it can't be used inside duration/delta/…_over",
    badWin:"{0}(): the time must be ≥ 0", cycle:"'{0}' depends on itself at the same moment",
    seriesSteps:"rule is too heavy for this much data (step limit {0})"
  }
};
class ExprError extends Error{
  constructor(code,args,pos){ super(code); this.code=code; this.args=args||[]; this.pos=pos||{line:1,col:1}; }
}
function fmtMsg(err, lang){
  const d=MSG[MSG[lang]?lang:"en"];
  const sub=s=>String(s).replace(/\{(\d)\}/g,(m,i)=>{ const a=err.args[+i]; return a&&a.code? (d[a.code]||a.code) : (a==null?"":a); });
  let m=sub(d[err.code]||err.code);
  if(err.hint) m+=" — "+String(d.didYou).replace("{0}",err.hint);
  return m;
}

/* ------------------------------------------------------------ tokenizer */
const OPS=["**","<=",">=","==","!=","&&","||","+","-","*","/","%","^","(",")",",","<",">","=","!","{","}",":",";"];
const CONT=new Set(["**","<=",">=","==","!=","&&","||","+","-","*","/","%","^","<",">","=","!",","]);
function tokenize(src){
  if(src.length>LIMITS.src) throw new ExprError("tooLong",[], {line:1,col:1});
  const toks=[]; let i=0, line=1, col=1, depth=0, atLineStart=true, startIndent=null;
  const push=(t,v,l,c,extra)=>toks.push(Object.assign({t,v,line:l,col:c},extra||{}));
  const adv=n=>{ for(let k=0;k<n;k++){ if(src[i]==="\n"){ line++; col=1; } else col++; i++; } };
  while(i<src.length){
    if(atLineStart){
      // measure indentation; skip blank / comment-only lines
      let j=i, w=0;
      while(j<src.length && (src[j]===" "||src[j]==="\t")){ w+= src[j]==="\t"?4:1; j++; }
      const rest=src[j];
      if(j>=src.length) { adv(j-i); break; }
      if(rest==="\n"||rest==="\r"||rest==="#"||(rest==="/"&&src[j+1]==="/")){
        adv(j-i);
        while(i<src.length && src[i]!=="\n") adv(1);
        if(i<src.length) adv(1);
        continue;
      }
      adv(j-i); atLineStart=false;
      if(startIndent===null) startIndent=w;
      else if(depth===0){
        // implicit continuation: a line that ends with a binary operator / and / or / not / ',' goes on
        const last=toks[toks.length-1];
        const cont=last && ((last.t==="op" && CONT.has(last.v)) || (last.t==="kw" && (last.v==="and"||last.v==="or"||last.v==="not")));
        if(!cont) push("nl",null,line,col,{indent:w});
      }
      continue;
    }
    const ch=src[i];
    if(ch==="\n"){ adv(1); if(depth===0) atLineStart=true; continue; }
    if(ch===" "||ch==="\t"||ch==="\r"){ adv(1); continue; }
    if(ch==="#"||(ch==="/"&&src[i+1]==="/")){ while(i<src.length && src[i]!=="\n") adv(1); continue; }
    if(ch==="\\" && (src[i+1]==="\n"||(src[i+1]==="\r"&&src[i+2]==="\n"))){ adv(src[i+1]==="\r"?3:2); continue; }
    const l=line, c=col;
    if(/[0-9.]/.test(ch)){
      const m=/^(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?/.exec(src.slice(i,i+64));
      if(!m) throw new ExprError("badNum",[ch],{line:l,col:c});
      let j=i+m[0].length, k=j;
      while(src[k]===" "||src[k]==="\t") k++;                       // "15 h": spaces allowed before the unit
      const wm=/^[A-Za-z_][A-Za-z_0-9]*/.exec(src.slice(k,k+24));
      const w=wm?wm[0]:"";
      if(w && has(UNITS,w)){
        push("num",Number(m[0])*UNITS[w],l,c,{time:true}); adv(k+w.length-i); continue;
      }
      if(k===j && /[A-Za-z_0-9.]/.test(src[j]||"")){
        if(w) throw new ExprError("badUnit",[w],{line:l,col:c});
        let q=j; while(q<src.length&&/[A-Za-z_0-9.]/.test(src[q])) q++;
        throw new ExprError("badNum",[src.slice(i,q)],{line:l,col:c});
      }
      push("num",Number(m[0]),l,c); adv(m[0].length); continue;
    }
    if(/[A-Za-z_]/.test(ch)){
      let j=i; while(j<src.length && /[A-Za-z_0-9]/.test(src[j])) j++;
      const w=src.slice(i,j);
      push(KW.has(w)&&!has(CONSTS,w)?"kw":(w==="true"||w==="false")?"kw":"id", w, l, c); adv(j-i); continue;
    }
    const op=OPS.find(o=>src.startsWith(o,i));
    if(!op) throw new ExprError("badChar",[ch],{line:l,col:c});
    if(op==="("||op==="{") depth+= op==="("?1:0;
    if(op===")") depth=Math.max(0,depth-1);
    push("op",op,l,c); adv(op.length);
  }
  push("eof",null,line,col);
  return {toks, startIndent:startIndent||0};
}

/* --------------------------------------------------------------- parser */
function parse(src){
  const {toks,startIndent}=tokenize(String(src==null?"":src));
  let p=0, depth=0;
  const peek=(k=0)=>toks[Math.min(p+k,toks.length-1)];
  const next=()=>toks[p++];
  const isOp=(v,k=0)=>{ const t=peek(k); return t.t==="op"&&t.v===v; };
  const isKw=(v,k=0)=>{ const t=peek(k); return t.t==="kw"&&t.v===v; };
  const desc=t=>t.t==="eof"?{code:"eof"}:t.t==="nl"?"newline":"'"+t.v+"'";
  const fail=(code,args,t)=>{ t=t||peek(); throw new ExprError(code,args,{line:t.line,col:t.col}); };
  const expectOp=v=>{ if(!isOp(v)) fail("expect",["'"+v+"'"]); return next(); };
  const enter=()=>{ if(++depth>LIMITS.depth) fail("deep"); }, leave=()=>{ depth--; };

  if(peek().t==="eof") fail("empty");

  /* expressions, lowest → highest precedence */
  function expr(){ enter(); const r=orExpr(); leave(); return r; }
  function orExpr(){
    let l=andExpr();
    for(;;){
      if(peek().t==="nl" && (isKw("or",1)||isOp("||",1))) next();
      if(!(isKw("or")||isOp("||"))) break;
      const t=next(); l={k:"or",a:l,b:andExpr(),at:t};
    }
    return l;
  }
  function andExpr(){
    let l=notExpr();
    for(;;){
      if(peek().t==="nl" && (isKw("and",1)||isOp("&&",1))) next();
      if(!(isKw("and")||isOp("&&"))) break;
      const t=next(); l={k:"and",a:l,b:notExpr(),at:t};
    }
    return l;
  }
  function notExpr(){
    if(isKw("not")||isOp("!")){ const t=next(); enter(); const r={k:"not",a:notExpr(),at:t}; leave(); return r; }
    return cmpExpr();
  }
  const CMP=["<","<=",">",">=","==","!="];
  function cmpExpr(){
    const first=addExpr();
    if(!(peek().t==="op" && CMP.includes(peek().v))) return first;
    const items=[first], ops=[];
    while(peek().t==="op" && CMP.includes(peek().v)){ ops.push(next().v); items.push(addExpr()); }
    return {k:"cmp", items, ops};            // chained: a < b < c  ==  a<b and b<c
  }
  function addExpr(){
    let l=mulExpr();
    while(isOp("+")||isOp("-")){ const t=next(); l={k:"bin",op:t.v,a:l,b:mulExpr(),at:t}; }
    return l;
  }
  function mulExpr(){
    let l=unary();
    while(isOp("*")||isOp("/")||isOp("%")){ const t=next(); l={k:"bin",op:t.v,a:l,b:unary(),at:t}; }
    return l;
  }
  function unary(){
    if(isOp("-")||isOp("+")){ const t=next(); enter(); const r={k:"neg",sign:t.v,a:unary(),at:t}; leave(); return r; }
    return power();
  }
  function power(){
    const base=primary();
    if(isOp("^")||isOp("**")){ const t=next(); enter(); const r={k:"bin",op:"^",a:base,b:unary(),at:t}; leave(); return r; }
    return base;
  }
  function primary(){
    const t=peek();
    if(t.t==="num"){ next(); return {k:"num",v:t.v,time:!!t.time,at:t}; }
    if(t.t==="kw" && (t.v==="true"||t.v==="false")){ next(); return {k:"num",v:t.v==="true",at:t}; }
    if(t.t==="id"){
      next();
      if(isOp("(")){
        next(); const args=[];
        if(!isOp(")")){ args.push(expr()); while(isOp(",")){ next(); args.push(expr()); } }
        expectOp(")");
        return {k:"call",name:t.v,args,at:t};
      }
      return {k:"name",name:t.v,at:t};
    }
    if(isOp("(")){ next(); const e=expr(); expectOp(")"); return e; }
    fail("unexpected",[desc(t)],t);
  }

  /* statements */
  const endOfStmt=braced=>{ const t=peek(); return t.t==="eof"||t.t==="nl"||isOp(";")||(braced&&isOp("}")); };
  function simple(indent,braced){
    const t=peek();
    if(isKw("return")){ next(); if(endOfStmt(braced)||isKw("else")) return {k:"ret",e:{k:"num",v:false},at:t}; return {k:"ret",e:expr(),at:t}; }
    if(t.t==="id" && isOp("=",1)){ next(); next(); return {k:"set",name:t.v,e:expr(),at:t}; }
    if(isKw("if")) return ifStmt(indent);
    const e=expr(); return {k:"expr",e,at:t};
  }
  function body(indent){
    if(isOp("{")){ next(); const b=suite(indent,true); expectOp("}"); return b; }
    if(isOp(":")){
      next();
      if(peek().t==="nl"){
        const n=peek().indent; if(n<=indent) fail("indent",[],peek());
        next(); return suite(n,false);
      }
      if(peek().t==="eof") fail("indent");
      return [simple(indent,false)];
    }
    fail("expect",[{code:"afterIf"}]);
  }
  function ifStmt(indent){
    const t=next(); enter();
    const cond=expr(); const then=body(indent); let other=null;
    // else / elif on the same line (after '}') or on the next line at the same indent
    if(peek().t==="nl" && peek().indent===indent && (isKw("else",1)||isKw("elif",1))) next();
    if(isKw("elif")){ other=[ifStmt(indent)]; }
    else if(isKw("else")){
      next();
      if(isKw("if")) other=[ifStmt(indent)];
      else other=body(indent);
    }
    leave();
    return {k:"if",cond,then,other,at:t};
  }
  function suite(indent,braced){
    const out=[];
    for(;;){
      while(isOp(";")) next();
      if(braced){ while(peek().t==="nl") next(); if(isOp("}")||peek().t==="eof") break; }
      else{
        const t=peek();
        if(t.t==="eof"||isOp("}")) break;
        if(t.t==="nl"){
          if(t.indent===indent){ next(); continue; }
          if(t.indent<indent) break;
          fail("badIndent",[],t);
        }
      }
      out.push(simple(indent,braced));
      const last=out[out.length-1], prevTok=toks[p-1];
      if(!endOfStmt(braced) && !(last.k==="if" && prevTok.t==="op" && prevTok.v==="}")) fail("unexpected",[desc(peek())]);
    }
    return out;
  }
  const prog=suite(startIndent,false);
  if(peek().t==="nl"){ const t=peek(); fail(t.indent<startIndent?"dedent":"badIndent",[],t); }
  if(peek().t!=="eof") fail("unexpected",[desc(peek())]);
  if(!prog.length) fail("empty");
  // t51u: per-rule settings (MERGE_GAP = …, MAX_EXCEPTIONS = …) are lifted out of the program
  const globals=[], main=[];
  for(const st of prog){
    if(st.k==="set" && has(GLOBALS,st.name)){
      if(globals.some(g=>g.name===st.name)) throw new ExprError("globalDup",[st.name],{line:st.at.line,col:st.at.col});
      globals.push(st);
    }else main.push(st);
  }
  for(const st of walkStmts(main)) if(st.k==="set" && has(GLOBALS,st.name)) throw new ExprError("globalTop",[st.name],{line:st.at.line,col:st.at.col});
  if(!main.length) fail("empty");
  // form (a): exactly one bare expression → its value is the result
  if(main.length===1 && main[0].k==="expr") return {form:"expr", e:main[0].e, globals};
  for(const st of walkStmts(main)) if(st.k==="expr") throw new ExprError("bareExpr",[],{line:st.at.line,col:st.at.col});
  return {form:"stmts", body:main, globals};
}
function* walkStmts(list){ for(const s of list){ yield s; if(s.k==="if"){ yield* walkStmts(s.then); if(s.other) yield* walkStmts(s.other); } } }
/* --------------------------------------------------------- name checking */
function lev(a,b){
  const m=a.length,n=b.length, d=Array.from({length:m+1},(_,i)=>[i].concat(new Array(n).fill(0)));
  for(let j=1;j<=n;j++) d[0][j]=j;
  for(let i=1;i<=m;i++) for(let j=1;j<=n;j++)
    d[i][j]=Math.min(d[i-1][j]+1,d[i][j-1]+1,d[i-1][j-1]+(a[i-1]===b[j-1]?0:1),
      (i>1&&j>1&&a[i-1]===b[j-2]&&a[i-2]===b[j-1])?d[i-2][j-2]+1:Infinity);
  return d[m][n];
}
function suggest(name, pool){
  let best=null, bd=3;
  for(const c of pool){ const d=lev(name.toLowerCase(),c); if(d<bd || (d===bd&&best===null&&d<=2)){ if(d<=Math.max(1,Math.min(2,c.length>>1))){ best=c; bd=d; } } }
  return best;
}
/* a window length / constant written with literals only (e.g. 15min, 2*pi) */
function isConstExpr(e){
  switch(e.k){
    case "num": return true;
    case "name": return has(CONSTS,e.name);
    case "neg": return isConstExpr(e.a);
    case "bin": return isConstExpr(e.a)&&isConstExpr(e.b);
    case "call": return has(FUNCS,e.name)&&e.args.every(isConstExpr);
  }
  return false;
}
function constEval(e){
  switch(e.k){
    case "num": return num(e.v);
    case "neg": return e.sign==="-"?-constEval(e.a):+constEval(e.a);
    case "bin":{ const a=constEval(e.a), b=constEval(e.b);
      switch(e.op){ case "+":return a+b; case "-":return a-b; case "*":return a*b; case "/":return a/b; case "%":return a%b; case "^":return Math.pow(a,b); } return NaN; }
    case "call": return FUNCS[e.name][2].apply(null,e.args.map(x=>constEval(x)));
  }
  return NaN;
}
const sugg=v=>String(Math.abs(v)<1e15?+v.toPrecision(12):v)+"s";
/* vars: {name: col}; aliases: {alias: name} */
function compile(src, opts){
  opts=opts||{};
  const vars=opts.vars||{}, aliases=opts.aliases||{}, lang=opts.lang||"en";
  try{
    const ast=parse(src);
    let uid=0, legacy=true;
    const E=(code,args,at)=>new ExprError(code,args,at?{line:at.line,col:at.col}:undefined);
    const assigned=list=>{ const s=new Set(); for(const st of walkStmts(list)) if(st.k==="set") s.add(st.name); return s; };
    const roName=n=>has(vars,n)||has(aliases,n)||has(CONSTS,n)||has(FUNCS,n)||has(SFUNCS,n)||has(GLOBALS,n)||has(UNITS,n);
    const topLocals=assigned(ast.form==="stmts"?ast.body:[]);
    const ltype=Object.create(null);
    const uses=new Set();
    const atOf=(n,fb)=>n.at||fb;
    const plainLit=n=>n.k==="num" && !n.time;
    const mismatch=(n,fb)=>plainLit(n)&&typeof n.v==="number" ? E("needUnit",[sugg(n.v)],atOf(n,fb)) : E("mixTime",[],atOf(n,fb));
    /* names and calls; returns the free local names of e (e.fv); sets e.ty = "t" (time) | "n" (number) */
    const check=(e,ctx)=>{
      e.uid=++uid; let fv=null;
      const add=f=>{ if(f&&f.length){ fv=fv||new Set(); f.forEach(x=>fv.add(x)); } };
      e.ty="n";
      switch(e.k){
        case "num": e.ty=e.time?"t":"n"; break;
        case "name":{
          const n=e.name;
          if(has(vars,n)){ e.col=vars[n]; e.v=n; uses.add(n); }
          else if(has(aliases,n) && has(vars,aliases[n])){ e.v=aliases[n]; e.col=vars[e.v]; uses.add(e.v); }
          else if(has(CONSTS,n)){ e.k="num"; e.v=CONSTS[n]; }
          else if(ctx.locals.has(n)){ e.k="local"; fv=new Set([n]); e.ty=ltype[n]||"n"; }
          else if(has(FUNCS,n)||has(SFUNCS,n)) throw E("expect",["'"+n+"(…)'"],e.at);
          else{
            const pool=Object.keys(vars).concat(Object.keys(CONSTS).filter(k=>k!=="inf"), [...ctx.locals]);
            const er=E("unknownVar",[n],e.at); er.hint=suggest(n,pool); throw er;
          }
          break;
        }
        case "call":{
          const n=e.name; let spec=null;
          if(has(FUNCS,n)) spec=FUNCS[n];
          else if(has(SFUNCS,n)){ e.k="scall"; spec=SFUNCS[n]; legacy=false; }
          else{
            const er=E(has(vars,n)||ctx.locals.has(n)?"notFn":"unknownFn",[n],e.at);
            er.hint=suggest(n,Object.keys(FUNCS).concat(Object.keys(SFUNCS))); throw er;
          }
          const [lo,hi]=spec; if(e.args.length<lo||e.args.length>hi) throw E("arity",[n, lo===hi?lo:lo+"–"+hi],e.at);
          const kinds=e.k==="scall"?spec[2]:null;
          if(kinds && kinds.indexOf("t")>=0) e.constWin=isConstExpr(e.args[1]);
          e.args.forEach((a,i)=>{
            const f=check(a,ctx); add(f);
            if(kinds && kinds[i]==="s" && f) for(const x of f) if(ctx.taint.has(x)) throw E("timeVar",[x],atOf(a,e.at));
          });
          if(e.k==="scall"){
            if(n==="duration") e.ty="t";
            else{
              if(e.args[0].ty==="t") throw E("mathTime",[n],atOf(e.args[0],e.at));
              const w=e.args[1]; if(w.ty!=="t") throw plainLit(w)&&typeof w.v==="number"?E("needUnit",[sugg(w.v)],atOf(w,e.at)):E("timeNum",[n],atOf(w,e.at));
            }
          }else if(n==="min"||n==="max"){
            const t0=e.args[0].ty; e.args.forEach(a=>{ if(a.ty!==t0) throw mismatch(a.ty==="n"?a:e.args[0],e.at); }); e.ty=t0;
          }else if(n==="abs"){ e.ty=e.args[0].ty; }
          else e.args.forEach(a=>{ if(a.ty==="t") throw E("mathTime",[n],atOf(a,e.at)); });
          break;
        }
        case "cmp":{
          e.items.forEach(x=>add(check(x,ctx)));
          const hasT=e.items.some(x=>x.ty==="t"), hasN=e.items.some(x=>x.ty==="n");
          if(hasT&&hasN) for(const x of e.items) if(x.ty==="n" && !(plainLit(x)&&x.v===0)) throw mismatch(x,e.items[0].at);
          break;
        }
        case "bin":{
          add(check(e.a,ctx)); add(check(e.b,ctx));
          const ta=e.a.ty, tb=e.b.ty, op=e.op;
          if(op==="+"||op==="-"){ if(ta!==tb) throw mismatch(ta==="n"?e.a:e.b,e.at); e.ty=ta; }
          else if(op==="*"){ if(ta==="t"&&tb==="t") throw E("timeMul",[],e.at); e.ty=(ta==="t"||tb==="t")?"t":"n"; }
          else if(op==="/"){ if(ta==="n"&&tb==="t") throw E("timeMul",[],e.at); e.ty=(ta==="t"&&tb==="n")?"t":"n"; }
          else if(op==="%"){ if(ta!==tb) throw E("timeMul",[],e.at); e.ty=ta; }
          else { if(ta==="t"||tb==="t") throw E("timeMul",[],e.at); }
          break;
        }
        case "and": case "or": add(check(e.a,ctx)); add(check(e.b,ctx)); break;
        case "not": add(check(e.a,ctx)); break;
        case "neg": add(check(e.a,ctx)); e.ty=e.a.ty; break;
      }
      e.fv=fv?[...fv].sort():[];
      return e.fv;
    };
    /* statements, in program order: which locals may hold an if-only value ("taint") */
    const checkS=(list,ctx,inIf)=>{
      for(const s of list){
        s.uid=++uid;
        if(s.k==="if"){
          check(s.cond,ctx);
          const before=new Set(ctx.taint);
          checkS(s.then,ctx,true); const a=new Set(ctx.taint);
          ctx.taint=new Set(before); if(s.other) checkS(s.other,ctx,true);
          a.forEach(x=>ctx.taint.add(x));
        }else if(s.k==="set"){
          if(roName(s.name)) throw E("assignRO",[s.name],s.at);
          const up=s.name.toUpperCase();
          if(up!==s.name && has(GLOBALS,up)){ const er=E("globalCase",[up],s.at); throw er; }
          const f=check(s.e,ctx);
          if(has(ltype,s.name) && ltype[s.name]!==s.e.ty) throw E("localType",[s.name],s.at);
          ltype[s.name]=s.e.ty;
          s.st=!inIf;
          if(inIf || f.some(x=>ctx.taint.has(x))) ctx.taint.add(s.name); else ctx.taint.delete(s.name);
        }else check(s.e,ctx);
      }
    };
    /* per-rule settings */
    const cfg={gap:0, allow:0};
    for(const g of ast.globals){
      const ctx={locals:new Set(),taint:new Set()};
      check(g.e,ctx);
      if(!isConstExpr(g.e)) throw E("globalConst",[g.name],g.at);
      const v=constEval(g.e);
      if(GLOBALS[g.name]==="t"){ if(g.e.ty!=="t"||!(v>=0)||!isFinite(v)) throw E("gapType",[],g.at); cfg.gap=v; }
      else { if(g.e.ty!=="n"||!(v>=0)||!Number.isInteger(v)) throw E("excType",[],g.at); cfg.allow=v; }
    }
    const top={locals:topLocals,taint:new Set()};
    if(ast.form==="expr") check(ast.e,top); else checkS(ast.body,top,false);
    let test, evalSeries;
    if(legacy){
      test=makeRunner(ast);
      evalSeries=pts=>{
        const n=pts?pts.length:0, mask=new Uint8Array(n); let error=null;
        for(let i=0;i<n;i++){
          try{ mask[i]=test(pts[i])?1:0; }
          catch(e){ if(!(e instanceof ExprError)) throw e; if(!error) error=e; }
        }
        return {mask, error};
      };
    }else{
      evalSeries=makeEngine(ast,cfg);
      test=row=>{ const r=evalSeries([row]); if(r.error) throw r.error; return !!r.mask[0]; };
    }
    return {ok:true, form:ast.form, uses:[...uses], series:!legacy, test, evalSeries, cfg};
  }catch(e){
    if(!(e instanceof ExprError)) throw e;
    return {ok:false, error:{code:e.code, line:e.pos.line, col:e.pos.col, msg:fmtMsg(e,lang)}};
  }
}
/* ----------------------------------------------------------- interpreter */
const MISSING={missing:true};
const num=v=>v===true?1:v===false?0:v;
const truthy=v=>v===true||(typeof v==="number"&&v!==0&&!Number.isNaN(v));
function makeRunner(ast){
  /* returns test(row) → true | false; throws RunError for step limit / unset local */
  return function test(row){
    let steps=0; const env=Object.create(null);
    const tick=at=>{ if(++steps>LIMITS.steps){ const e=new ExprError("steps",[LIMITS.steps],at?{line:at.line,col:at.col}:undefined); e.runtime=true; throw e; } };
    const ev=e=>{
      tick(e.at);
      switch(e.k){
        case "num": return e.v;
        case "name":{ const v=row[e.col]; if(typeof v!=="number"||!isFinite(v)) throw MISSING; return v; }
        case "local":{ if(!(e.name in env)){ const x=new ExprError("unset",[e.name],{line:e.at.line,col:e.at.col}); x.runtime=true; throw x; } return env[e.name]; }
        case "neg":{ const v=num(ev(e.a)); return e.sign==="-"?-v:+v; }
        case "not": return !truthy(ev(e.a));
        case "and": return truthy(ev(e.a)) && truthy(ev(e.b));
        case "or":  return truthy(ev(e.a)) || truthy(ev(e.b));
        case "cmp":{
          let l=num(ev(e.items[0]));
          for(let i=0;i<e.ops.length;i++){
            const r=num(ev(e.items[i+1])), op=e.ops[i];
            const ok= op==="<"?l<r : op==="<="?l<=r : op===">"?l>r : op===">="?l>=r : op==="=="?l===r : l!==r;
            if(!ok) return false; l=r;
          }
          return true;
        }
        case "bin":{
          const a=num(ev(e.a)), b=num(ev(e.b));
          switch(e.op){ case "+":return a+b; case "-":return a-b; case "*":return a*b; case "/":return a/b;
            case "%":return a%b; case "^":return Math.pow(a,b); }
          return NaN;
        }
        case "call":{ const f=FUNCS[e.name][2]; return f.apply(null,e.args.map(x=>num(ev(x)))); }
      }
      return NaN;
    };
    const RET={};
    const exec=list=>{
      for(const s of list){
        tick(s.at);
        if(s.k==="ret"){ RET.v=ev(s.e); return true; }
        if(s.k==="set"){ env[s.name]=ev(s.e); continue; }
        if(s.k==="if"){ if(truthy(ev(s.cond))){ if(exec(s.then)) return true; } else if(s.other){ if(exec(s.other)) return true; } }
      }
      return false;
    };
    try{
      if(ast.form==="expr") return truthy(ev(ast.e));
      return exec(ast.body) ? truthy(RET.v) : false;
    }catch(err){
      if(err===MISSING) return false;
      throw err;
    }
  };
}

/* ------------------------------------------------------ series interpreter
   Used for rules that call duration / delta / *_over.  The whole program is run
   once per sample j (oldest first).  Variables set by a plain `name = …` line are
   bound BY NAME (the formula, not one value), so a time function can evaluate
   them at other moments; values are memoised per (formula, bindings of its free
   variables) in typed arrays, so each formula is computed at most once per
   sample.  A variable set inside an if only has a value at the current moment:
   using it inside duration/delta/*_over is an error. */
function makeEngine(ast,cfg){
  return function evalSeries(pts, opt){
    const n=pts?pts.length:0, mask=new Uint8Array(n);
    const vals=opt&&opt.values?new Float64Array(n).fill(NaN):null;   // raw result per sample (tests)
    if(!n) return {mask, error:null, vals};
    const ts=new Float64Array(n); for(let i=0;i<n;i++) ts[i]=+pts[i][0];
    /* data segments: never look across a sample-to-sample spacing > 3× its neighbours */
    const s0=new Int32Array(n), s1=new Int32Array(n);
    const dt=i=>ts[i+1]-ts[i];
    const bridged=i=>{ const d=dt(i); if(!(d>0)) return true; const a=i>0?dt(i-1):0, b=i<n-2?dt(i+1):0, ref=Math.max(a,b); return ref===0?true:d<=3*ref; };
    for(let i=0, st=0;i<n;i++){ s0[i]=st; if(i===n-1||!bridged(i)){ for(let k=st;k<=i;k++) s1[k]=i; st=i+1; } }
    const pos=[]; for(let i=0;i<n-1;i++){ const d=dt(i); if(d>0) pos.push(d); }
    pos.sort((a,b)=>a-b);
    const med=pos.length?pos[pos.length>>1]:60, tol=med*0.25;     // window edges tolerate clock jitter
    /* the time each sample "owns" (half way to its neighbours, like the shaded band) */
    const half=(i,side)=>{
      const j=side<0?i-1:i;
      if(j>=0 && j<n-1 && bridged(j)) return dt(j)/2;
      const k=side<0?i:i-1;
      if(k>=0 && k<n-1 && bridged(k) && dt(k)>0) return dt(k)/2;
      return med/2;
    };
    let steps=0;
    const budget=Math.min(LIMITS.seriesMaxSteps, LIMITS.steps*n);
    const rt=(code,args,at)=>{ const x=new ExprError(code,args,at?{line:at.line,col:at.col}:undefined); x.runtime=true; return x; };
    const over=()=>{ const x=rt("steps",[LIMITS.steps]); x.budget=true; return x; };
    const tick=()=>{ if(++steps>budget) throw over(); };
    const lookup=(sc,name)=>{ for(let s=sc;s;s=s.parent) if(s.name===name) return s.b; return null; };
    /* memo key of a formula = node + identity of whatever its free variables are bound to; null = not memoisable */
    function bkey(b){ if(b.key===undefined) b.key=b.k===0?null:thunkKey(b.node,b.sc); return b.key; }
    function thunkKey(node,sc){
      const fv=node.fv;
      if(!fv||!fv.length) return "#"+node.uid;
      let k="#"+node.uid+"[";
      for(let i=0;i<fv.length;i++){
        const b=lookup(sc,fv[i]);
        if(!b){ k+="u,"; continue; }
        const bk=bkey(b); if(bk===null) return null;
        k+=bk+",";
        if(k.length>3000) return null;
      }
      return k+"]";
    }
    const memo=new Map();
    function entry(key){
      if(key===null) return null;
      let en=memo.get(key);
      if(!en){ if(memo.size>=LIMITS.memo) return null; en={t:new Int8Array(n), v:new Float64Array(n), err:null}; memo.set(key,en); }
      return en;
    }
    /* 1 number · 2 true · 3 false · 4 missing · 5 error · 6 being computed */
    function readEn(en,node,sc,k){
      if(!en) return ev(node,sc,k);
      switch(en.t[k]){
        case 1: return en.v[k]; case 2: return true; case 3: return false;
        case 4: throw MISSING; case 5: throw en.err.get(k); case 6: throw rt("cycle",[node.name||"?"],node.at);
      }
      en.t[k]=6;
      try{
        const v=ev(node,sc,k);
        if(v===true) en.t[k]=2; else if(v===false) en.t[k]=3; else { en.v[k]=v; en.t[k]=1; }
        return v;
      }catch(x){
        if(x===MISSING){ en.t[k]=4; throw x; }
        if(x instanceof ExprError && !x.budget){ en.t[k]=5; (en.err||(en.err=new Map())).set(k,x); throw x; }
        en.t[k]=0; throw x;
      }
    }
    /* every scope object caches what it resolved (memo entries per node uid), so each long key is built once */
    const ROOT={parent:null,name:null,b:null};
    function cached(sc,slot,uid,make){
      let m=sc[slot]; if(!m) m=sc[slot]=new Map();
      let v=m.get(uid); if(v===undefined){ v=make(); m.set(uid,v===undefined?null:v); }
      return v;
    }
    const thunkEntry=(node,sc)=>cached(sc,"_en",node.uid,()=>entry(thunkKey(node,sc)));
    const acc=(node,sc)=>{ const en=thunkEntry(node,sc); return k=>readEn(en,node,sc,k); };
    const asBool=f=>k=>{ try{ return truthy(f(k)); }catch(x){ if(x===MISSING) return false; throw x; } };
    const asNum=f=>k=>num(f(k));
    const evalThunk=(node,sc,j)=>readEn(thunkEntry(node,sc),node,sc,j);

    const ckey=(tag,e,sc,idx)=>{ let k=tag+e.uid; for(const i of idx){ const t=thunkKey(e.args[i],sc); if(t===null) return null; k+="|"+t; } return k; };
    const scans=new Map();
    function scanEntry(key){
      if(key===null) return {t:new Int8Array(n), v:new Float64Array(n)};     // not shareable: private result
      let en=scans.get(key); if(!en){ if(scans.size>=LIMITS.memo) return {t:new Int8Array(n), v:new Float64Array(n)}; en={t:new Int8Array(n), v:new Float64Array(n)}; scans.set(key,en); }
      return en;
    }
    const callEntry=(tag,e,sc,idx)=>cached(sc,"_sc"+tag,e.uid,()=>scanEntry(ckey(tag,e,sc,idx)));
    const secs=(e,sc,j,i)=>{
      const v=num(ev(e.args[i],sc,j));
      if(typeof v!=="number"||Number.isNaN(v)||v<0) throw rt("badWin",[e.name],e.at);
      return v;
    };

    /* ---- duration(c): all stretches of c over the whole series, computed once per call site */
    let Ledge=null, Redge=null;
    function edges(){ if(Ledge) return; Ledge=new Float64Array(n); Redge=new Float64Array(n); for(let i=0;i<n;i++){ Ledge[i]=ts[i]-half(i,-1); Redge[i]=ts[i]+half(i,1); } }
    function computeDur(en,c){
      edges();
      const tv=new Uint8Array(n);
      for(let k=0;k<n;k++){ tick(); tv[k]=c(k)?1:0; }
      const G=cfg.gap, N=cfg.allow;
      for(let a=0;a<n;a=s1[a]+1){
        const b=s1[a];
        let i=a;
        while(i<=b){
          if(!tv[i]){ i++; continue; }
          const start=i; let last=i, used=0, j=i+1;
          while(j<=b){
            tick();
            if(tv[j]){ last=j; j++; continue; }
            let r=j; while(r<=b && !tv[r]) r++;
            if(r>b) break;
            const hole=Ledge[r]-Redge[last], len=r-j;
            if(G>0 && hole<G){ /* short break: free */ }
            else if(used+len<=N){ used+=len; }
            else break;
            j=r;
          }
          const L=Redge[last]-Ledge[start];
          for(let k=start;k<=last;k++){ en.v[k]=L; en.t[k]=1; }
          i=last+1;
        }
      }
      for(let k=0;k<n;k++) if(!en.t[k]){ en.v[k]=0; en.t[k]=1; }
    }
    /* ---- delta(x, N): x now − x at the last sample at or before (now − N); needs that much history in the data segment,
         and samples no further than ~2N apart (coarser data → not available, never a bucket-sized "rate") */
    function pastIndex(j,N){
      const a=s0[j], target=ts[j]-N+tol;
      let k=j-1;
      while(k>a && ts[k]>target){ k--; steps++; }
      if(k<a || ts[k]>target) return -1;
      if(ts[j]-ts[k]>2*N+tol) return -1;            // data too sparse here (e.g. coarse overview buckets): a 'change in N' can't be told
      return k;
    }
    /* ---- windows over [now − N, now]: sliding for constant N (cached per segment), direct otherwise */
    const wins=new Map();
    function slidingAgg(kind,node,sc,j,back){
      const en=cached(sc,"_w"+kind+back,node.uid,()=>{
        const tk=thunkKey(node,sc); if(tk===null) return null;
        const key=kind+"|"+back+"|"+tk;
        let x=wins.get(key);
        if(!x){ if(wins.size>=LIMITS.memo) return null; x={t:new Int8Array(n), v:new Float64Array(n)}; wins.set(key,x); }
        return x;
      });
      if(!en) return undefined;
      if(en.t[j]){ if(en.t[j]===4) throw MISSING; return en.v[j]; }
      const a=s0[j], b=s1[j], f=asNum(acc(node,sc));
      const m=b-a+1, vv=new Float64Array(m), okv=new Uint8Array(m);
      let off=0, haveOff=false;
      for(let k=a;k<=b;k++){ tick(); try{ const v=f(k); vv[k-a]=v; okv[k-a]=1; if(!haveOff){ off=v; haveOff=true; } }catch(x){ if(x!==MISSING) throw x; } }
      const dq=new Int32Array(m); let h=0, q=0, L=a, R=a, sum=0, sq=0, cnt=0;
      const mm=kind==="min"||kind==="max";
      const better=kind==="min"?(x,y)=>x<=y:(x,y)=>x>=y;
      for(let k=a;k<=b;k++){
        const lo=ts[k]-back-tol, hi=ts[k];
        while(R<=b && ts[R]<=hi){
          if(okv[R-a]){ const v=vv[R-a];
            if(mm){ while(q>h && better(v,vv[dq[q-1]-a])) q--; dq[q++]=R; }
            else { const d=v-off; sum+=d; sq+=d*d; cnt++; } }
          R++;
        }
        while(L<R && ts[L]<lo){
          if(okv[L-a]){ if(mm){ if(q>h && dq[h]===L) h++; } else { const d=vv[L-a]-off; sum-=d; sq-=d*d; cnt--; } }
          L++;
        }
        steps++;
        let r, miss=false;
        if(mm) r= q>h ? vv[dq[h]-a] : (kind==="min"?Infinity:-Infinity);
        else if(kind==="sum") r= cnt? sum+off*cnt : 0;
        else if(!cnt) miss=true;
        else if(kind==="avg") r=sum/cnt+off;
        else { const mu=sum/cnt; r=Math.sqrt(Math.max(0,sq/cnt-mu*mu)); }
        en.t[k]=miss?4:1; en.v[k]=r;
      }
      if(steps>budget) throw over();
      if(en.t[j]===4) throw MISSING;
      return en.v[j];
    }
    function windowAgg(kind,f,j,back){
      const lo=ts[j]-back-tol;
      let m=kind==="min"?Infinity:kind==="max"?-Infinity:0, c=0, sum=0, sq=0, off=0, haveOff=false;
      const take=k=>{
        let v; try{ v=f(k); }catch(x){ if(x===MISSING) return; throw x; }
        if(kind==="min"){ if(v<m) m=v; } else if(kind==="max"){ if(v>m) m=v; }
        else { if(!haveOff){ off=v; haveOff=true; } const d=v-off; sum+=d; sq+=d*d; }
        c++;
      };
      for(let k=j;k>=s0[j] && ts[k]>=lo;k--){ steps++; take(k); }
      for(let k=j+1;k<=s1[j] && ts[k]<=ts[j];k++){ steps++; take(k); }
      if(steps>budget) throw over();
      if(kind==="min"||kind==="max") return m;
      if(kind==="sum") return sum+off*c;
      if(!c) throw MISSING;
      if(kind==="avg") return sum/c+off;
      const mu=sum/c; return Math.sqrt(Math.max(0,sq/c-mu*mu));
    }
    function over_(kind,e,sc,j){
      const back=secs(e,sc,j,1);
      if(e.constWin && back<=40*86400){ const r=slidingAgg(kind,e.args[0],sc,j,back); if(r!==undefined) return r; }
      return windowAgg(kind,asNum(acc(e.args[0],sc)),j,back);
    }
    const SER={
      duration(e,sc,j){
        const en=callEntry("D",e,sc,[0]);
        if(!en.t[j]) computeDur(en,asBool(acc(e.args[0],sc)));
        return en.v[j];
      },
      delta(e,sc,j){
        const f=asNum(acc(e.args[0],sc));
        const k=pastIndex(j,secs(e,sc,j,1));
        if(k<0) throw MISSING;
        return f(j)-f(k);
      },
      min_over(e,sc,j){ return over_("min",e,sc,j); }, max_over(e,sc,j){ return over_("max",e,sc,j); },
      avg_over(e,sc,j){ return over_("avg",e,sc,j); }, sum_over(e,sc,j){ return over_("sum",e,sc,j); },
      std_over(e,sc,j){ return over_("std",e,sc,j); }
    };
    Object.setPrototypeOf(SER,null);

    function ev(e,sc,j){
      tick();
      switch(e.k){
        case "num": return e.v;
        case "name":{ const v=pts[j][e.col]; if(typeof v!=="number"||!isFinite(v)) throw MISSING; return v; }
        case "local":{
          const b=lookup(sc,e.name);
          if(!b) throw rt("unset",[e.name],e.at);
          if(b.k===0){ if(b.row!==j) throw rt("timeVar",[e.name],e.at); return b.v; }
          return evalThunk(b.node,b.sc,j);
        }
        case "neg":{ const v=num(ev(e.a,sc,j)); return e.sign==="-"?-v:+v; }
        case "not": return !truthy(ev(e.a,sc,j));
        case "and": return truthy(ev(e.a,sc,j)) && truthy(ev(e.b,sc,j));
        case "or":  return truthy(ev(e.a,sc,j)) || truthy(ev(e.b,sc,j));
        case "cmp":{
          let l=num(ev(e.items[0],sc,j));
          for(let i=0;i<e.ops.length;i++){
            const r=num(ev(e.items[i+1],sc,j)), op=e.ops[i];
            const ok= op==="<"?l<r : op==="<="?l<=r : op===">"?l>r : op===">="?l>=r : op==="=="?l===r : l!==r;
            if(!ok) return false; l=r;
          }
          return true;
        }
        case "bin":{
          const a=num(ev(e.a,sc,j)), b=num(ev(e.b,sc,j));
          switch(e.op){ case "+":return a+b; case "-":return a-b; case "*":return a*b; case "/":return a/b;
            case "%":return a%b; case "^":return Math.pow(a,b); }
          return NaN;
        }
        case "call":{ const f=FUNCS[e.name][2]; return f.apply(null,e.args.map(x=>num(ev(x,sc,j)))); }
        case "scall": return SER[e.name](e,sc,j);
      }
      return NaN;
    }
    function execList(list,sc,j){
      for(const s of list){
        tick();
        if(s.k==="ret") return {done:true, v:ev(s.e,sc,j)};
        if(s.k==="set"){
          if(s.st){ const p=sc; sc=cached(p,"_kid",s.uid,()=>({parent:p, name:s.name, b:{k:1, node:s.e, sc:p}})); }
          else sc={parent:sc, name:s.name, b:{k:0, v:ev(s.e,sc,j), row:j}};
          continue;
        }
        if(s.k==="if"){
          const br=truthy(ev(s.cond,sc,j)) ? s.then : s.other;
          if(br){ const r=execList(br,sc,j); if(r.done) return r; sc=r.sc; }
        }
      }
      return {done:false, sc};
    }
    let error=null;
    for(let j=0;j<n;j++){
      try{
        let v;
        if(ast.form==="expr") v=ev(ast.e,ROOT,j);
        else { const r=execList(ast.body,ROOT,j); v=r.done?r.v:false; }
        mask[j]=truthy(v)?1:0;
        if(vals) vals[j]=num(v);
      }catch(x){
        if(x===MISSING) continue;
        if(x instanceof ExprError){ if(!error) error=x; if(x.budget) break; continue; }
        throw x;
      }
    }
    return {mask, error, steps, vals};
  };
}

/* ------------------------------------------------------- t51u migration
   Old rules had two extra boxes: "min duration" D and "merge gaps <" G (minutes).
   They are gone; the same behaviour is written in the rule text:
       MERGE_GAP = G
       duration(<old condition>) >= D
   migrateDuration(src, minS, gapS) → {text, mode}
     mode "none"  nothing to do (both 0)
     "wrap"       single expression, or statements without if: the condition is wrapped
     "tree"       statements with if/elif/else: turned into one condition, then wrapped
     "annot"      could not be rewritten safely: text kept, a comment + MERGE_GAP added  */
function fmtDur(sec){
  if(sec>0 && sec%3600===0) return (sec/3600)+"h";
  if(sec>0 && sec%60===0) return (sec/60)+"min";
  return +sec.toFixed(3)+"s";
}
function unparse(e,top){
  const P=s=>top?s:"("+s+")";
  switch(e.k){
    case "num": return typeof e.v==="boolean"? (e.v?"true":"false") : e.time? fmtDur(e.v) : String(e.v);
    case "name": return e.name;
    case "neg": return e.sign+unparse(e.a,false);
    case "not": return P("not "+unparse(e.a,false));
    case "and": return P(unparse(e.a,false)+" and "+unparse(e.b,false));
    case "or": return P(unparse(e.a,false)+" or "+unparse(e.b,false));
    case "cmp": return P(e.items.map((x,i)=>(i?" "+e.ops[i-1]+" ":"")+unparse(x,false)).join(""));
    case "bin": return P(unparse(e.a,false)+" "+e.op+" "+unparse(e.b,false));
    case "call": return e.name+"("+e.args.map(x=>unparse(x,true)).join(", ")+")";
  }
  throw new Error("unparse "+e.k);
}
function migrateDuration(src, minS, gapS){
  minS=+minS||0; gapS=+gapS||0;
  if(!(minS>0||gapS>0)) return {text:src, mode:"none"};
  const header=gapS>0?"MERGE_GAP = "+fmtDur(gapS)+"\n":"";
  const tail=minS>0?">= "+fmtDur(minS):"> 0s";
  const annot=()=>({mode:"annot", text:"# t51u: the old fields (min duration "+fmtDur(minS)+", merge gap "+fmtDur(gapS)+") were removed; wrap the condition: duration(…) "+tail+"\n"+header+src});
  let ast;
  try{ ast=parse(src); }catch(e){ if(e instanceof ExprError) return annot(); throw e; }
  if(ast.globals.length || /\bduration\s*\(/.test(src)) return annot();
  const done=(body,mode)=>{ const text=header+body; return text.length>3800?annot():{text,mode}; };
  if(ast.form==="expr"){
    const s=src.trim();
    return done(/[#\n]|\/\//.test(s) ? "duration(\n"+s+"\n) "+tail : "duration("+s+") "+tail, "wrap");
  }
  const stmts=[...walkStmts(ast.body)];
  if(!stmts.some(s=>s.k==="if")){
    const out=[];
    for(const s of ast.body){
      if(s.k==="set") out.push(s.name+" = "+unparse(s.e,true));
      else if(s.k==="ret"){ out.push("return duration("+unparse(s.e,true)+") "+tail); return done(out.join("\n"),"wrap"); }
    }
    return {text:src, mode:"none"};            // never returns → always false
  }
  /* decision tree: sets are substituted, each `return e` becomes a leaf, the rest of the program
     after an if is continued inside every branch */
  let nodes=0; const cap=()=>{ if(++nodes>6000) throw new Error("cap"); };
  const inl=(e,sub)=>{
    cap();
    switch(e.k){
      case "num": return e;
      case "name": return has(sub,e.name)?sub[e.name]:e;
      case "neg": case "not": return Object.assign({},e,{a:inl(e.a,sub)});
      case "and": case "or": case "bin": return Object.assign({},e,{a:inl(e.a,sub),b:inl(e.b,sub)});
      case "cmp": return Object.assign({},e,{items:e.items.map(x=>inl(x,sub))});
      case "call": return Object.assign({},e,{args:e.args.map(x=>inl(x,sub))});
    }
    throw new Error("inl "+e.k);
  };
  const conv=(list,i,sub,cont)=>{
    cap();
    if(i>=list.length) return cont(sub);
    const s=list[i];
    if(s.k==="set"){ const s2=Object.assign(Object.create(null),sub); s2[s.name]=inl(s.e,sub); return conv(list,i+1,s2,cont); }
    if(s.k==="ret") return inl(s.e,sub);
    const C=inl(s.cond,sub), after=sb=>conv(list,i+1,sb,cont);
    const T=conv(s.then,0,sub,after), El=s.other?conv(s.other,0,sub,after):after(sub);
    const lit=(x,v)=>x.k==="num" && x.v===v, nt=x=>({k:"not",a:x});
    if(lit(T,true)&&lit(El,false)) return C;
    if(lit(T,false)&&lit(El,true)) return nt(C);
    if(lit(T,true)) return {k:"or",a:C,b:El};
    if(lit(El,false)) return {k:"and",a:C,b:T};
    if(lit(T,false)) return {k:"and",a:nt(C),b:El};
    if(lit(El,true)) return {k:"or",a:nt(C),b:T};
    return {k:"or", a:{k:"and",a:C,b:T}, b:{k:"and",a:nt(C),b:El}};
  };
  try{
    const tree=conv(ast.body,0,Object.create(null),()=>({k:"num",v:false}));
    return done("duration(\n"+unparse(tree,true)+"\n) "+tail,"tree");
  }catch(e){ if(e instanceof Error && /^(cap|inl|unparse)/.test(e.message)) return annot(); throw e; }
}

/* safe wrapper used by the charts: never throws; remembers the first runtime error */
function predicate(compiled, lang){
  let firstErr=null;
  const f=row=>{
    try{ return compiled.test(row); }
    catch(e){
      if(e instanceof ExprError){ if(!firstErr) firstErr={code:e.code,line:e.pos.line,col:e.pos.col,msg:fmtMsg(e,lang)}; return false; }
      throw e;
    }
  };
  f.error=()=>firstErr;
  return f;
}
/* t50u: evaluate a compiled rule over a whole series of rows ([ts, col1, …], oldest first).
   → {mask: Uint8Array (1 = rule true), error: first runtime error or null}.  Never throws. */
function evalRows(compiled, pts, lang, opt){
  const r=compiled.evalSeries(pts||[], opt);
  const e=r.error;
  return {mask:r.mask, steps:r.steps, vals:r.vals, error: e? {code:e.code,line:e.pos.line,col:e.pos.col,msg:fmtMsg(e,lang)} : null};
}

const API={compile, predicate, evalRows, parse, tokenize, LIMITS, FUNCS:Object.keys(FUNCS), SFUNCS:Object.keys(SFUNCS),
  CONSTS:["pi","e","true","false","inf"], UNITS:Object.keys(UNITS), GLOBALS:Object.keys(GLOBALS), migrateDuration, fmtMsg, ExprError};
global.RoomExpr=API;
if(typeof module!=="undefined" && module.exports) module.exports=API;
})(typeof window!=="undefined"?window:globalThis);
