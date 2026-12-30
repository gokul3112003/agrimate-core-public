const $=id=>document.getElementById(id),fields=['n','p','k','form','stock'];
let tamil=false,mode='clear',photoURL='',fileError=false;
const t=(a,b)=>tamil?b:a;
const money=v=>'₹'+v.toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2});
const translate=()=>{
  document.documentElement.lang=t('en','ta');
  for(const el of document.querySelectorAll('[data-ta]')){
    if(!el.dataset.en)el.dataset.en=el.textContent;
    el.textContent=t(el.dataset.en,el.dataset.ta);
  }
  $('lang').textContent=t('தமிழ்','English');
};
function network(){
  $('net').textContent=navigator.onLine?t('Runs locally','உள்ளூரில் இயங்கும்'):t('Offline','இணையமின்றி');
}
function render(){
  network();
  const photo=mode==='photo';
  $('source').textContent=photo?t('LOCAL PHOTO','உங்கள் படம்'):t('SYNTHETIC CARD · kg/ha','மாதிரி அட்டை · கிலோ/ஹெக்டேர்');
  $('reader').textContent=photo?t('Read manually. Your photo stays on this device.','படத்தைப் பார்த்து அளவுகளை உள்ளிடவும்.'):t('Local digit matching · fixed sample layout','மாதிரி அட்டையில் உள்ள இலக்கங்களை ஒப்பிடுதல்');
  $('tip').textContent=fileError?t('Image unavailable. Choose a JPEG, PNG or WebP under 8 MB.','8 MB க்குக் குறைவான படத்தைத் தேர்வு செய்யவும்.'):
    photo?t('Type the printed values. Use only this demo profile and kg/ha.','கிலோ/ஹெக்டேர் அளவுகளை மட்டும் உள்ளிடவும்.'):
    mode==='smudge'?t('K was obscured. Check the practice lab copy → K = 230 kg/ha. Enter it below.','மங்கிய K மதிப்பைச் சரிபார்க்கவும். மாதிரி ஆய்வக நகலில் K = 230 கிலோ/ஹெக்டேர்.'):
    mode==='unit'?t('The number alone is ambiguous. The lab copy confirms P₂O₅. Select oxide below.','ஆய்வக நகலில் P₂O₅ உள்ளது. ஆக்சைடைத் தேர்வு செய்யவும்.'):
    t('Compare the suggestions with the card. Confirm all three readings.','மூன்று மதிப்புகளையும் அட்டையுடன் சரிபார்க்கவும்.');
  const input=Object.fromEntries(fields.map(k=>[k,$(k).value.trim()]));
  input.review=$('review').checked;
  const r=plan(input);
  const errors={
    form:t('Check the phosphorus form before calculating.','பாஸ்பரஸ் வடிவத்தைத் தேர்வு செய்யவும்.'),
    range:t('Outside this profile’s tested range. Check the report, units and soil series.','இந்த வகையின் சோதனை வரம்பிற்கு வெளியே உள்ளது. அளவுகளைச் சரிபார்க்கவும்.'),
    stock:t('Enter valid stock in kg, or 0.','கையிருப்பை கிலோவில் உள்ளிடவும்.'),
    review:t('Confirm the readings on the card to unlock your shopping list.','பட்டியலைப் பார்க்க அட்டை மதிப்புகளை உறுதி செய்யவும்.')
  };
  $('result').hidden=!!r.error||fileError;
  $('state').textContent=fileError?$('tip').textContent:r.error?(errors[r.error]||t('Check the missing or invalid reading for ','சரிபார்க்க வேண்டிய அளவு ')+r.error.toUpperCase()):'';
  for(const k of fields)$(k).setAttribute('aria-invalid',String((r.field||r.error)===k));
  $('eq').textContent='';
  if(r.error||fileError){for(const k of ['rows','total','math','delta'])$(k).textContent='';return;}
  $('total').textContent=money(r.cost);
  $('delta').textContent=r.avoided?money(r.avoided)+t(' less to pay today vs zero stock',' இன்று குறையும் செலவு'):t('Try 5 kg of DAP stock to compare.','5 கிலோ கையிருப்புடன் ஒப்பிடவும்.');
  const names=['DAP',t('Urea','யூரியா',''),'MOP'];
  $('rows').innerHTML=names.map((name,i)=>'<tr><td>'+name+'</td><td>'+r.kg[i].toFixed(1)+' kg</td><td>'+r.bags[i]+' × '+[50,45,50][i]+' kg</td><td>'+money(r.bags[i]*[1350,266.5,1500][i])+'</td></tr>').join('');
  $('math').textContent=t('DAP to buy before rounding up to 50 kg bags','வாங்க வேண்டிய DAP அளவு')+' · '+r.kg[0]+' − '+input.stock+' → '+Math.max(0,r.kg[0]-Number(input.stock)).toFixed(1)+' kg. '+t('Stock changes purchases only.','கையிருப்பு வயலுக்கான அளவை மாற்றாது.');
  $('eq').textContent='P = '+r.p+' kg/ha. N = 196 − 0.29Nₛ, P₂O₅ = max(25, 94.5 − 1.28Pₛ), K₂O = 175 − 0.42Kₛ → '+r.targets.join(' / ')+' kg/ha. P₂O₅ × 0.4364 → P. DAP supplies 18% N and 46% P₂O₅. Credit its N before calculating urea.';
}
function reset(m){
  mode=m;fileError=false;
  if(photoURL){URL.revokeObjectURL(photoURL);photoURL='';}
  $('photo').hidden=true;$('photo').removeAttribute('src');$('card').hidden=m==='photo';
  $('review').checked=false;$('stock').value='0';
  if(m!=='photo')$('file').value='';
  const data=m==='photo'?['','','']:renderCard($('card'),m);
  ['n','p','k'].forEach((id,i)=>$(id).value=data[i]);
  $('form').value=m==='unit'||m==='photo'?'':'P';
  for(const id of ['clear','unit','smudge'])$(id).setAttribute('aria-pressed',String(m===id));
  render();
}
for(const id of ['clear','unit','smudge'])$(id).onclick=()=>reset(id);
for(const id of fields)$(id).oninput=()=>{if(id!=='stock')$('review').checked=false;render();};
$('review').onchange=render;
$('zero').onclick=()=>{$('stock').value='0';render();};
$('five').onclick=()=>{$('stock').value='5';render();};
$('lang').onclick=()=>{tamil=!tamil;translate();render();};
$('file').onchange=()=>{
  const file=$('file').files[0];if(!file)return;
  reset('photo');fileError=true;render();
  if(file.size>8000000||!['image/jpeg','image/webp','image/png'].includes(file.type))return;
  const img=$('photo'),url=photoURL=URL.createObjectURL(file);
  img.onload=()=>{if(url===photoURL){fileError=false;img.hidden=false;render();}};
  img.src=url;
};
$('save').onclick=()=>{
  if($('result').hidden)return;
  const content=['AgriMate · Thanjavur / CR 1009 / 1 acre',mode,'N / P / K (kg/ha) '+['n','p','k'].map(k=>$(k).value).join(' / ')+' ('+$('form').value+')','DAP stock (kg) '+$('stock').value,$('rows').parentElement.innerText,$('total').textContent,$('math').textContent,$('eq').textContent,document.querySelector('footer').textContent].join('\n');
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([content],{type:'text/plain;charset=utf-8'}));a.download='AgriMate-plan.txt';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1500);
};
window.addEventListener('online',network);window.addEventListener('offline',network);
reset('clear');
