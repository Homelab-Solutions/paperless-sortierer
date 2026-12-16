(function(){
// Auge-Symbol in Passwortfeldern: zeigen/verbergen
document.querySelectorAll('.pwfeld .auge').forEach(function(b){
  b.addEventListener('click',function(){
    var f=b.parentNode.querySelector('input');var zeigen=f.type==='password';
    f.type=zeigen?'text':'password';b.setAttribute('aria-pressed',zeigen?'true':'false');
    b.setAttribute('aria-label',zeigen?'Passwort verbergen':'Passwort anzeigen');
    b.querySelector('.zu').hidden=!zeigen;b.querySelector('.auf').hidden=zeigen;
  });
});
// Sicherheitsabfrage vor gefährlichen Aktionen
document.querySelectorAll('form[data-frage]').forEach(function(f){
  f.addEventListener('submit',function(e){if(!confirm(f.getAttribute('data-frage')))e.preventDefault();});
});
// Weitere Zeile (Personen, Aliase)
document.querySelectorAll('[data-zeile-plus]').forEach(function(b){
  b.addEventListener('click',function(){
    var t=document.getElementById(b.getAttribute('data-zeile-plus'));var z=t.querySelector('tr:last-child').cloneNode(true);
    z.querySelectorAll('input').forEach(function(i){i.value='';});z.querySelectorAll('select').forEach(function(s){s.selectedIndex=0;});
    t.appendChild(z);
  });
});
// SMTP: Anbieter füllt Host/Port/SSL vor; Felder speichern automatisch
var anb=document.getElementById('anbieter');
if(anb){anb.addEventListener('change',function(){
  var o=anb.options[anb.selectedIndex];if(!o.dataset.host)return;
  document.getElementById('host').value=o.dataset.host;document.getElementById('port').value=o.dataset.port;
  document.getElementById('ssl').checked=o.dataset.ssl==='1';speichere();});}
var smtp=document.getElementById('smtp-form'),zeit=null,st=document.getElementById('smtp-status');
function speichere(){
  if(!smtp)return;var d=new FormData(smtp);
  fetch('/admin/mail/speichern',{method:'POST',body:new URLSearchParams(d),headers:{'Accept':'application/json'}})
   .then(function(r){return r.json();}).then(function(j){st.textContent=j.meldung;st.className='hilfe '+(j.ok?'gruen':'gelb');
     if(j.ok){var p=document.getElementById('passwort');if(p.value){p.value='';p.placeholder='hinterlegt – zum Ändern neu eingeben';}}})
   .catch(function(){st.textContent='Speichern fehlgeschlagen';st.className='hilfe gelb';});
}
if(smtp){smtp.querySelectorAll('input').forEach(function(i){
  i.addEventListener(i.type==='checkbox'?'change':'input',function(){clearTimeout(zeit);zeit=setTimeout(speichere,700);});});}
})();
