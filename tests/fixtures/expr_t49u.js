/* t49u — RoomExpr: a tiny, safe expression language for highlight rules.
   Real tokenizer → recursive-descent parser → AST interpreter.  No eval, no
   new Function, no property access, no loops; only whitelisted functions.
   Two forms:
     (a) one expression          feels_like > 28 and hum > 60
     (b) statements              x = temp - 0.5
                                 if x > 30 or (temp > 28 and hum > 70):
                                     return true
                                 elif hum > 80: return true
                                 else:
                                     return false
         Braces work too:        if (temp > 30) { return true } else { return false }
   No return in form (b) means false.  A sensor value that is missing (null /
   NaN) makes the whole sample "not matching". */
(function(global){
"use strict";

const LIMITS={src:4000, depth:60, steps:5000};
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
Object.setPrototypeOf(CONSTS,null); Object.setPrototypeOf(FUNCS,null);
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
    afterIf:"':' or '{' after the if condition", eol:"end of line or ';'", var:"a variable name"
  },
  zh:{
    badChar:"無法辨識的字元 '{0}'", badNum:"數字格式錯誤 '{0}'", tooLong:"判斷式太長",
    expect:"這裡應該是 {0}", unexpected:"不該出現 {0}", unknownVar:"未知的變數 '{0}'",
    didYou:"是不是要寫 {0}？", unknownFn:"未知的函式 '{0}'", notFn:"'{0}' 不是函式",
    arity:"{0}() 需要 {1} 個參數", assignRO:"不能指定值給 '{0}'", empty:"規則是空的",
    indent:"這裡需要縮排的區塊", badIndent:"多餘的縮排", dedent:"縮排對不齊",
    deep:"巢狀太深", steps:"運算步數超過上限（{0}）", unset:"'{0}' 在指定值之前就被使用",
    bareExpr:"敘述必須是 'return …'、'名稱 = …' 或 'if …'", eof:"規則結尾",
    afterIf:"if 條件後面的 ':' 或 '{'", eol:"換行或 ';'", var:"變數名稱"
  }
};
class ExprError extends Error{
  constructor(code,args,pos){ super(code); this.code=code; this.args=args||[]; this.pos=pos||{line:1,col:1}; }
}
function fmtMsg(err, lang){
  const d=MSG[lang==="zh"?"zh":"en"];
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
      let j=i+m[0].length;
      if(/[A-Za-z_0-9.]/.test(src[j]||"")){ let k=j; while(k<src.length&&/[A-Za-z_0-9.]/.test(src[k])) k++;
        throw new ExprError("badNum",[src.slice(i,k)],{line:l,col:c}); }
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
    if(t.t==="num"){ next(); return {k:"num",v:t.v}; }
    if(t.t==="kw" && (t.v==="true"||t.v==="false")){ next(); return {k:"num",v:t.v==="true"}; }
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
  // form (a): exactly one bare expression → its value is the result
  if(prog.length===1 && prog[0].k==="expr") return {form:"expr", e:prog[0].e};
  for(const s of walkStmts(prog)) if(s.k==="expr") throw new ExprError("bareExpr",[],{line:s.at.line,col:s.at.col});
  return {form:"stmts", body:prog};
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
/* vars: {name: col}; aliases: {alias: name} */
function compile(src, opts){
  opts=opts||{};
  const vars=opts.vars||{}, aliases=opts.aliases||{}, lang=opts.lang||"en";
  try{
    const ast=parse(src);
    const locals=new Set();
    if(ast.form==="stmts") for(const s of walkStmts(ast.body)) if(s.k==="set"){
      const n=s.name;
      if(has(vars,n)||has(aliases,n)||has(CONSTS,n)||has(FUNCS,n)) throw new ExprError("assignRO",[n],{line:s.at.line,col:s.at.col});
      locals.add(n);
    }
    const uses=new Set();
    const pool=Object.keys(vars).concat(Object.keys(CONSTS).filter(k=>k!=="inf"), [...locals]);
    const check=e=>{
      if(!e) return;
      switch(e.k){
        case "name":{
          const n=e.name;
          if(has(vars,n)){ e.col=vars[n]; e.v=n; uses.add(n); }
          else if(has(aliases,n) && has(vars,aliases[n])){ e.v=aliases[n]; e.col=vars[e.v]; uses.add(e.v); }
          else if(has(CONSTS,n)){ e.k="num"; e.v=CONSTS[n]; }
          else if(locals.has(n)){ e.k="local"; }
          else if(has(FUNCS,n)){ throw new ExprError("expect",["'"+n+"(…)'"],{line:e.at.line,col:e.at.col}); }
          else{ const er=new ExprError("unknownVar",[n],{line:e.at.line,col:e.at.col}); er.hint=suggest(n,pool); throw er; }
          break;
        }
        case "call":{
          if(!has(FUNCS,e.name)){
            const er=new ExprError(has(vars,e.name)||locals.has(e.name)?"notFn":"unknownFn",[e.name],{line:e.at.line,col:e.at.col});
            er.hint=suggest(e.name,Object.keys(FUNCS)); throw er;
          }
          const [lo,hi]=FUNCS[e.name];
          if(e.args.length<lo||e.args.length>hi) throw new ExprError("arity",[e.name, lo===hi?lo:lo+"–"+hi],{line:e.at.line,col:e.at.col});
          e.args.forEach(check); break;
        }
        case "cmp": e.items.forEach(check); break;
        case "bin": case "and": case "or": check(e.a); check(e.b); break;
        case "not": case "neg": check(e.a); break;
      }
    };
    const checkS=list=>list.forEach(s=>{
      if(s.k==="if"){ check(s.cond); checkS(s.then); if(s.other) checkS(s.other); }
      else check(s.e);
    });
    if(ast.form==="expr") check(ast.e); else checkS(ast.body);
    const run=makeRunner(ast);
    return {ok:true, form:ast.form, uses:[...uses], test:run};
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

const API={compile, predicate, parse, tokenize, LIMITS, FUNCS:Object.keys(FUNCS), CONSTS:["pi","e","true","false"], fmtMsg, ExprError};
global.RoomExpr=API;
if(typeof module!=="undefined" && module.exports) module.exports=API;
})(typeof window!=="undefined"?window:globalThis);
