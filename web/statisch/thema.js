// Design wählen (Automatisch, Dunkel, Hell, Papier, Tinte), im Browser merken; wird im <head> geladen, damit nichts aufblitzt.
(function(){
var SCHL='ps-thema',ERLAUBT=['auto','dunkel','hell','papier','tinte'],d=document.documentElement,
    mq=window.matchMedia?window.matchMedia('(prefers-color-scheme: light)'):null;
function gewaehlt(){var w='auto';try{w=localStorage.getItem(SCHL)||'auto';}catch(e){}return ERLAUBT.indexOf(w)<0?'auto':w;}
function setze(w){d.setAttribute('data-thema',w==='auto'?(mq&&mq.matches?'hell':'dunkel'):w);}
setze(gewaehlt());
if(mq&&mq.addEventListener)mq.addEventListener('change',function(){if(gewaehlt()==='auto')setze('auto');});
document.addEventListener('DOMContentLoaded',function(){
  var s=document.getElementById('thema-wahl');if(!s)return;
  s.value=gewaehlt();
  s.addEventListener('change',function(){try{localStorage.setItem(SCHL,s.value);}catch(e){}setze(s.value);});
});
})();
