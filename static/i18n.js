/* Room IoT i18n core (t60u).
   Only English ships today. Every page module keeps its strings in per-module tables shaped
   { en:{key:"text"} } and looks them up with its own tr()/t(); the language comes from here.
   To add a language later: register a table for it per module (RoomI18n.register(module, "xx", table)
   or add an "xx" table next to "en"), add the language to RoomI18n.languages and the <option> in the
   header picker. Until a language has a pack, lang() always answers "en" (even if localStorage
   still says something else), so stale settings cannot switch the UI into a language with no strings. */
(function(G){
"use strict";
const DEFAULT="en";
const packs={};                       // packs[module][lang] = {key:text}
const LANGS=[{code:"en", label:"EN"}];
function ls(k){ try{ return localStorage.getItem(k); }catch(e){ return null; } }
function known(code){ return LANGS.some(l=>l.code===code); }
function lang(){ const c=ls("lang"); return known(c)?c:DEFAULT; }
function languages(){ return LANGS.slice(); }
function register(mod, code, table){ (packs[mod]||(packs[mod]={}))[code]=Object.assign(packs[mod][code]||{}, table); }
function fill(s, vars){ return vars?String(s).replace(/\{(\w+)\}/g,(m,k)=>vars[k]!=null?vars[k]:m):String(s); }
/* t(table, key, vars): table is a module's { en:{…}, xx:{…} }; falls back to English, then to the key */
function t(table, key, vars){
  const L=lang(); const d=table&&table[L], e=table&&table[DEFAULT];
  const s=(d&&d[key]!=null)?d[key]:(e&&e[key]!=null)?e[key]:key;
  return typeof s==="function"?s(vars):fill(s, vars);
}
G.RoomI18n={DEFAULT, lang, languages, register, t, fill, known};
if(typeof module!=="undefined") module.exports=G.RoomI18n;
})(typeof window!=="undefined"?window:globalThis);
