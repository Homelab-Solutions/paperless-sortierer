(function(){
var pre=document.getElementById('log'),st=document.getElementById('status'),ak=document.getElementById('aktuell'),
    knopf=document.getElementById('jetzt'),pos=-1,folgen=true,tick=0;
pre.addEventListener('scroll',function(){folgen=pre.scrollTop+pre.clientHeight>=pre.scrollHeight-30;});
function setze(d){
  if(d.laeuft){st.textContent='läuft gerade (seit '+d.start+')';st.className='gruen';}
  else if(d.pausiert){st.textContent='pausiert';st.className='gelb';}
  else{st.textContent='wartet, nächster Lauf '+d.naechster;st.className='grau';}
  if(knopf)knopf.disabled=d.laeuft;
  if(d.laeuft&&d.aktuell){ak.hidden=false;ak.textContent='Bearbeitet gerade #'+d.aktuell.id+' – '+d.aktuell.titel+' (seit '+d.aktuell.seit.slice(11)+')';}
  else if(d.laeuft){ak.hidden=false;ak.textContent='Lauf gestartet, sucht Dokumente …';}
  else ak.hidden=true;
}
function hole(){
  fetch('/live?ab='+pos,{cache:'no-store'}).then(function(r){return r.json();}).then(function(d){
    if(pos<0)pre.textContent='';
    if(d.zeilen.length){pre.textContent+=(pre.textContent?'\n':'')+d.zeilen.join('\n');
      var z=pre.textContent.split('\n');if(z.length>1000)pre.textContent=z.slice(-1000).join('\n');
      if(folgen)pre.scrollTop=pre.scrollHeight;}
    pos=d.pos;setze(d);
  }).catch(function(){st.textContent='Verbindung unterbrochen …';st.className='gelb';})
  .finally(function(){setTimeout(hole,document.hidden?10000:2000);});
}
hole();
})();
